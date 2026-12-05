# Architecture

## 1. Technology decisions (evaluated, not "use everything")

| Area | Choice | Why | Considered / deferred |
|---|---|---|---|
| Language | Python 3.11+ (tested 3.13) | Quant ecosystem; one language for research and production code paths | — |
| Numerics | NumPy, pandas (2.x/3.x compatible), SciPy, statsmodels, scikit-learn | Standard, audited implementations (ADF, cointegration, OLS) | `arch` package — replaced by an own GARCH(1,1) MLE (verified on simulated data) to avoid a heavy dependency |
| ML | scikit-learn, XGBoost, LightGBM, hmmlearn; LSTM optional (PyTorch) | Gradient boosting and linear models are the right first tools; deep learning only if it beats them OOS after costs | PyTorch not installed by default (large); LSTM code path skips with a clear message |
| API | FastAPI + Uvicorn (asyncio) | Typed, async, OpenAPI docs for free, WebSocket support | Flask/Django (sync, heavier) |
| Database | PostgreSQL + TimescaleDB in production; SQLite for single-user/tests | One SQLAlchemy schema runs on both; hypertables + compression for ticks/bars when Timescale exists | InfluxDB/kdb+ (extra system, licensing) |
| Messaging | In-process bus by default; Redis pub/sub when `QF_REDIS_URL` is set | Zero setup on a laptop; multi-process when needed | Kafka (overkill for one trader) |
| Frontend | React 18 + TypeScript + Vite, TradingView Lightweight Charts | Static build served by FastAPI, no Node server in production | Next.js — SSR adds a second runtime with no benefit for a single-user terminal |
| Backtesting | Own engines (target-weight + event-driven) sharing the execution fill model | Research and simulation use **the same** FillSimulator and Ledger, so accounting cannot diverge; full control of costs and look-ahead | QuantConnect LEAN — excellent but C#-hosted; integration is a documented next step (export strategies as LEAN algorithms) rather than a dependency |
| Broker APIs | OANDA v20 REST (httpx) and IBKR via `ib_async` behind one `Broker` interface | Both offer FX, practice/paper accounts and Canadian eligibility (see BROKER_COMPARISON) | FIX (needs institutional onboarding) |
| Infra | Docker Compose, GitHub Actions CI with TimescaleDB + Redis services, structured logging with secret redaction, pg_dump backups | Reproducible, minimal ops | Kubernetes (unnecessary at this scale) |

## 2. System architecture

```mermaid
flowchart LR
  subgraph Sources
    CSV[CSV / Yahoo files]
    DUK[Dukascopy ticks]
    OAN[OANDA v20]
    IB[IBKR TWS/Gateway]
    CAL[Economic calendar]
  end
  subgraph P1[P1 Market Intelligence]
    ING[Ingestion + validation + repair] --> DB[(PostgreSQL / TimescaleDB)]
    RT[Real-time engine: spread monitor, bar aggregator]
    AN[Analytics: sessions, vol, strength, correlation, regime]
  end
  subgraph P2[P2 Research Lab]
    ST[Strategies] --> BT[Engines: portfolio + event-driven]
    BT --> VAL[IS/OOS, WFA, MC, PBO, DSR, robustness]
    VAL --> REP[Research reports]
  end
  subgraph P3[P3 Signal Engine]
    MTF[MTF features] --> ENG[4 engines] --> GR[Grading + ranking]
    NT[No-trade engine] --> GR
  end
  subgraph P5[P5 Risk]
    PRE[Pre-trade checks] --> SIGN[HMAC-signed decision]
    MON[Surveillance + breach procedure]
  end
  subgraph P4[P4 Execution]
    OMS[OMS: verify signature, dedupe] --> BRK[Broker adapters]
    WD[Watchdog]
  end
  subgraph P6[P6 Terminal]
    API[FastAPI + WebSocket] --> UI[React dashboards]
    ALR[Alerts: Telegram]
    RPT[Reports: PDF/Excel]
  end
  Sources --> ING
  OAN & IB --> RT
  DB --> P2 & P3
  VAL -- validated OOS stats --> GR
  GR -- Signal --> PRE
  SIGN --> OMS
  BRK -- fills --> MON
  BUS{{Event bus}}:::bus
  RT & GR & OMS & MON --> BUS --> API & ALR
  AUD[(Hash-chained audit trail)]
  GR & PRE & OMS & BRK --> AUD
  classDef bus fill:#ffe9a8
```

## 3. Component view (packages and dependencies)

```mermaid
flowchart TB
  qcore --> qmarket & qrisk & qresearch & qsignals & qexec & qterminal
  qmarket --> qresearch & qsignals
  qrisk --> qexec
  qmarket & qresearch & qsignals & qexec & qrisk --> qterminal
```
`qexec` verifies risk decisions with `qcore.security`, so it never imports strategy or signal code; `qrisk` never
imports `qsignals` — the risk layer is independent of signal generation by construction.

## 4. Data flow of one trading decision

```mermaid
sequenceDiagram
  participant F as Feed (bar/quote)
  participant B as Sim/Broker
  participant S as SignalRuntime
  participant R as RiskEngine
  participant O as OMS
  participant A as AuditTrail
  F->>B: bar t+1 open (fill pending orders, check SL/TP)
  F->>S: bar t close
  S->>A: signal_generated (with market snapshot)
  S->>R: OrderIntent (sized from stop distance)
  R->>A: risk_decision (all checks, signed)
  R-->>O: RiskDecision + HMAC
  O->>O: verify signature & intent hash, dedupe client_order_id
  O->>A: order_request
  O->>B: submit (with SL/TP)
  B-->>O: fill(s)
  O->>A: fill / trade_closed (same correlation id = signal id)
```

## 5. Database schema

```mermaid
erDiagram
  instruments ||--o{ bars : has
  instruments ||--o{ ticks : has
  bars { string symbol PK; string timeframe PK; timestamptz ts PK; float open; float high; float low; float close; float volume; float spread; string source }
  ticks { string symbol PK; timestamptz ts PK; int seq PK; float bid; float ask }
  data_quality_reports { int id PK; string symbol; bool passed; float score; json report }
  economic_events { string event_id PK; timestamptz ts; string currency; string impact }
  backtest_runs { string run_id PK; string strategy_id; json params; string data_hash; json out_of_sample; json walk_forward; string decision }
  strategy_stats { string strategy_id PK; string symbol PK; string timeframe PK; int n_trades; float expectancy_r; bool validated }
  signals { string signal_id PK; timestamptz ts; string symbol; string direction; string grade; json payload; string outcome }
  risk_decisions { string decision_id PK; string intent_id; bool approved; json payload }
  orders { string order_id PK; string client_order_id UK; string status; json payload }
  fills { string fill_id PK; string order_id; float price; float slippage_pips; float commission }
  trades { string trade_id PK; timestamptz closed_at; float net_pnl; json payload }
  equity_snapshots { timestamptz ts PK; string account PK; float equity }
  risk_incidents { string incident_id PK; string limit_name; string action; json details }
  audit_log { bigint seq PK; string event_type; string correlation_id; json payload; string prev_hash; string hash }
  signals ||--o{ risk_decisions : "evaluated by"
  risk_decisions ||--o| orders : authorises
  orders ||--o{ fills : produces
  fills }o--|| trades : closes
```
Hypertables (TimescaleDB): `bars`, `ticks`, `equity_snapshots`. Compression/retention: `deploy/sql/apply_timescale_policies.sql`.

## 6. API architecture

| Method & path | Purpose |
|---|---|
| `GET /api/health` | liveness, mode, risk state |
| `GET /api/market`, `GET /api/market/bars/{symbol}` | Dashboard 1 (prices, bid/ask, spreads, vol, sessions, calendar, regime, strength, correlation, data quality) |
| `GET /api/signals` | Dashboard 2 (ranked latest, history, engine statistics) |
| `GET /api/execution` | Dashboard 3 (positions, pending/executed orders, fills, slippage, commissions, history) |
| `GET /api/performance` | Dashboard 4 (equity, P&L by day/week/month, Sharpe, Sortino, PF, win rate, DD, by strategy) |
| `GET /api/risk`, `POST /api/risk/emergency-stop`, `POST /api/risk/reset` | Dashboard 5 + emergency controls |
| `GET /api/lab`, `POST /api/lab/study` | Dashboard 6 (strategies, backtests, validation, ranking) |
| `GET /api/system`, `GET /api/audit/{correlation_id}` | Dashboard 7 (component health, audit verification, logs) |
| `POST /api/simulation/replay`, `GET /api/reports[/{name}]` | run simulation, download reports |
| `WS /ws` | live stream of signals, orders, risk alerts, health, quotes |

OpenAPI: `/docs`. Bearer-token auth when `QF_API_TOKEN` is set.

## 7. Security architecture

* **Secrets** only in environment / `.env` (git-ignored); `SecretStr` everywhere; log filter redacts token/password patterns; no endpoint returns secrets (tested).
* **Risk cannot be bypassed:** every `RiskDecision` is HMAC-SHA256 signed over (decision, intent id, intent content hash, approval, approved size). The OMS rejects unsigned, forged, re-used or post-approval-modified orders (tested).
* **Live trading** needs `QF_LIVE_TRADING_ENABLED=true` *and* `config/live_authorization.yaml` (operator, ≤30-day validity, full checklist, ≥20 paper days, SHA-256 of the current risk limits). Re-checked on every live order. Broker adapters refuse live endpoints/ports without the guard.
* **Audit trail** append-only and hash-chained; verification detects modification, deletion or reordering (tested on SQLite and PostgreSQL).
* **Network:** API bound to 127.0.0.1 by default (Docker publishes only on localhost); use a TLS reverse proxy + token to expose it. Path-traversal-safe report downloads (tested).
* **Least privilege:** container runs as non-root; DB password via env.

## 8. Deployment architecture

```mermaid
flowchart LR
  user((Browser / phone)) -->|https + token via reverse proxy| T[terminal container :8000]
  T --> DB[(timescaledb container, volume pgdata)]
  T --> RD[(redis container, AOF volume)]
  T -->|practice/live REST| OANDA[(OANDA)]
  T -->|TWS API| TWS[IB Gateway on host]
  BK[backup profile: pg_dump] --> DB
  T --> TG[Telegram Bot API]
```
Single host is sufficient for one trader. Backups: `docker compose --profile backup run --rm backup` (schedule daily).
