# QuantForge — Quantitative Trading Ecosystem (Forex first)

Six interconnected platforms sharing one core library, one database schema, one event bus, one audit
trail and one configuration:

| # | Platform | Package | What it does |
|---|---|---|---|
| 0 | Shared core | `packages/qcore` | Domain models, instruments, FX maths, cost & fill models, ledger, metrics, DB schema/repository, event bus, hash-chained audit trail, risk-decision signing |
| 1 | Quantitative Market Intelligence | `platforms/p1_market_intel` (`qmarket`) | Ingestion (CSV, Dukascopy ticks, OANDA, IBKR), validation & repair, storage, sessions, volatility, currency strength, correlation, regimes, spread monitor, economic calendar, real-time engine |
| 2 | Research & Backtesting Lab | `platforms/p2_research_lab` (`qresearch`) | 10 required strategies + 3 scalping strategies, portfolio & event-driven engines, IS/OOS, walk-forward, Monte Carlo, sensitivity, robustness, PBO/DSR, regime analysis, statistical toolkit, ML framework, portfolio construction, ranking, reports |
| 3 | Forex Signal Engine | `platforms/p3_signal_engine` (`qsignals`) | 4 independent engines, multi-timeframe (M1/M5/M15/H1 or D1/W1), NO-TRADE engine, grading, validated-statistics ranking, outcome evaluation, streaming runtime |
| 4 | Execution Engine | `platforms/p4_execution` (`qexec`) | OMS, simulated/paper broker, OANDA & IBKR adapters, live-trading guard, duplicate prevention, reconciliation, watchdog, emergency shutdown |
| 5 | Risk Management | `platforms/p5_risk` (`qrisk`) | Signed pre-trade checks, limits, kill switch, breach procedure, VaR/CVaR (3 methods), stress tests, exposure, strategy suspension |
| 6 | Trading Terminal | `platforms/p6_terminal` (`qterminal`) | FastAPI gateway + React/TypeScript dashboards (7), WebSocket, Telegram alerts, PDF/Excel reports |

**Status (verified in this build):** 112 automated tests pass (unit, real-data, PostgreSQL 16, Redis 7).
The end-to-end acceptance run passes all 10 criteria on both SQLite and PostgreSQL
([reports/E2E_RESULT.md](reports/E2E_RESULT.md)). See [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for exactly
what is implemented, tested, credential-dependent or not yet done.

> **Safety defaults.** Everything runs in SIMULATION or PAPER mode. Real-money trading is disabled and needs
> two independent human keys (environment flag + a signed, expiring authorisation file pinned to the exact
> risk limits). No strategy can reach a broker without a cryptographically signed risk approval.

## What the research found (on your data)

* Your Yahoo daily files contain a **vendor artifact**: the "close" is a start-of-day snapshot (equal to the
  open on 55–74% of days) while high/low happen *after* it. Used as-is, any high/low feature leaks the future —
  our first ML run showed an impossible Sharpe ≈ 2 for exactly this reason. P1 now detects this and rebuilds
  causal bars automatically; after the fix the ML "edge" disappears. Details: [docs/RESEARCH_FINDINGS.md](docs/RESEARCH_FINDINGS.md).
* After costs and validation, **no strategy qualifies for paper trading yet**. `stat_arb` (factor-neutral
  residual reversion) is the strongest candidate — OOS Sharpe 1.29, 75% positive walk-forward folds, survives
  2× spread — but fails the Deflated-Sharpe threshold (0.76 < 0.90) and earns only ~2.6%/yr at ~2% volatility (OOS). Full
  tables: [reports/research/SUMMARY.md](reports/research/SUMMARY.md).
* **Scalping cannot be researched on daily data.** The three scalping strategies refuse to run on D1. Download
  intraday bid/ask data first (`qmarket dukascopy ...`, free, runs on your PC).

## Fastest start on Windows

Double-click `LANCER_QUANTFORGE.bat` (or run it from *Anaconda Prompt*). First run installs everything (3-5 min), then opens **http://127.0.0.1:8000**.

## Quick start (Windows, with your Anaconda install)

```powershell
cd C:\path\to\quantforge
conda create -n quantforge python=3.12 -y
conda activate quantforge
pip install -e packages/qcore[postgres,redis] -e platforms/p1_market_intel -e platforms/p5_risk -e platforms/p2_research_lab -e platforms/p3_signal_engine -e platforms/p4_execution -e platforms/p6_terminal
pip install -r requirements-dev.txt
copy .env.example .env                     # then edit QF_RISK_SIGNING_KEY at least
python -m pytest packages/qcore/tests platforms -q     # ~1 minute
python scripts/run_research.py             # research reports  -> reports/research
python scripts/run_e2e.py                  # acceptance run    -> reports/E2E_RESULT.md
qterminal serve --replay                   # http://127.0.0.1:8000  (simulation runs at start)
```

The frontend is pre-built in `platforms/p6_terminal/frontend/dist`. To rebuild it (Node 20+):
`cd platforms/p6_terminal/frontend && npm install && npm run build`. Linux/macOS: `make install test e2e serve`.

Production-style stack (TimescaleDB + Redis + terminal): `docker compose -f deploy/docker-compose.yml --env-file .env up -d --build`.

## Repository layout

```
quantforge/
├── packages/qcore/            shared core (models, costs, fills, ledger, metrics, db, bus, audit, security)
├── platforms/
│   ├── p1_market_intel/       qmarket   — data & market intelligence
│   ├── p2_research_lab/       qresearch — strategies, backtesting, validation, ML, portfolio
│   ├── p3_signal_engine/      qsignals  — signal engines, no-trade, grading, ranking
│   ├── p4_execution/          qexec     — OMS, brokers, live guard, watchdog
│   ├── p5_risk/               qrisk     — risk engine & analytics
│   └── p6_terminal/           qterminal — API, dashboards (frontend/), alerts, reports
├── config/                    *.example.yaml templates (risk limits, live authorisation, instruments, calendar)
├── data/raw/yahoo_daily/      your 7 Yahoo daily files (git-ignored)
├── deploy/                    Dockerfile, docker-compose (TimescaleDB, Redis), SQL
├── docs/                      architecture, broker comparison, user manual, research findings
├── reports/                   research reports, E2E results, generated daily/weekly/monthly reports
├── scripts/                   run_research.py, run_e2e.py
├── tests/integration/         PostgreSQL/TimescaleDB + Redis tests
├── .github/workflows/ci.yml   CI with TimescaleDB + Redis service containers
└── DEVELOPMENT_LOG.md
```

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — stack decisions, system/component/data-flow/DB/API/security/deployment diagrams
* [docs/USER_MANUAL.md](docs/USER_MANUAL.md) — installation, daily operation, data, paper trading, alerts, emergencies, path to live
* [docs/BROKER_COMPARISON.md](docs/BROKER_COMPARISON.md) — Interactive Brokers vs Forex-focused alternatives for a Canadian resident
* [docs/RESEARCH_FINDINGS.md](docs/RESEARCH_FINDINGS.md) — data artifact, research results, what to do next
* [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) — features, tests, bugs found & fixed, limitations, remaining work
* API reference: run the terminal and open `http://127.0.0.1:8000/docs` (OpenAPI)

Not investment advice. Backtests are simulations under stated assumptions; past performance does not predict future results.


## P7 — Multi-asset terminal (Vercel)
107 instruments (FX, stocks by sector, indices, commodities, futures with roll calendar, crypto), transparent ranking for 4 profiles, opportunity plans, MT-style charts 1m→1y, 12 dashboards, versioned history. Worker = GitHub Action `market-scan`. See `docs/P7_MULTIASSET_VERCEL.md`.


## Version 3 (déc. 2026)
Terminal en français : sélection complète des périodes, en-tête unique et menu en 14 sections, graphiques type MT4/MT5 (comparaisons, navigation, sélection de plage), actualités et calendrier économique, risque (VaR/CVaR, stress tests, limites, arrêt d'urgence), rapports à dates libres, notifications. Détails : `docs/TERMINAL_V3_FR.md`. Public : https://ai-forex-algorithmic-trading.vercel.app
