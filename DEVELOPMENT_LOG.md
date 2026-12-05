# Development log

Build date: 2026-12-05. Environment: Linux, Python 3.13, pandas 3.0, PostgreSQL 16, Redis 7, Node 22.
Data: the user's 7 Yahoo daily files (2021-01-21 → 2026-01-19), no intraday or bid/ask data.

## Test status

| Suite | Tests | Result |
|---|---|---|
| qcore (shared core) | 17 | pass |
| P1 qmarket | 13 | pass |
| P2 qresearch | 39 | pass (incl. no-look-ahead test for all 10 strategies) |
| P3 qsignals | 8 | pass (incl. MTF causality) |
| P4 qexec | 12 | pass |
| P5 qrisk | 13 | pass |
| P6 qterminal | 6 | pass (API contract, reports, alerts, token auth) |
| Integration (PostgreSQL 16 + Redis 7) | 4 | pass |
| **Total** | **112** | **112 passed, 0 failed** |
| End-to-end acceptance (10 criteria) | SQLite and PostgreSQL | **all PASS** (`reports/E2E_RESULT*.md`) |
| Frontend | `tsc` strict + Vite build | pass; 7 dashboards rendered in headless Chrome (desktop + mobile), 0 console errors |
| Docker | `docker compose config` | valid; **images not built/run** (no Docker daemon in the build environment) |

## Feature status matrix

Legend: ✅ implemented & tested · 🔑 implemented, needs your credentials to run · 🌐 implemented, needs network from your PC · ⏳ not yet implemented

### P1 Market Intelligence
| Feature | Status |
|---|---|
| Historical ingestion: Yahoo/yfinance CSV, generic CSV | ✅ (real files) |
| Data validation (14 checks), cleaning, spike repair, snapshot-close artifact detection & causal rebuild | ✅ (real files) |
| Storage (SQLite/PostgreSQL upserts), inventory, quality reports | ✅ (both DBs) |
| TimescaleDB hypertables + compression/retention SQL | ⚠️ code path written; TimescaleDB extension not available in build env → **untested** (CI uses the timescale image) |
| Dukascopy tick download → M1 bid/ask bars | ✅ decoder byte-level tested · 🌐 download untested (outbound blocked here) |
| OANDA candles + pricing stream | ✅ parsers (schema fixtures) · 🔑 live calls untested |
| IBKR history + streaming (ib_async) | 🔑 untested (needs TWS/Gateway) |
| Economic calendar: ForexFactory JSON, manual CSV, news-window filter | ✅ parsers · 🌐 fetch untested |
| Sessions (DST-aware), volatility, currency strength, correlation, regime classifier, derived crosses | ✅ |
| Real-time engine: feed → spread monitor → bar aggregator → DB + bus, reconnect | ✅ with replay feed; live feeds 🔑 |
| Market intelligence dashboard | ✅ |

### P2 Research Lab
| Feature | Status |
|---|---|
| 10 required strategies with spec (hypothesis, maths, rules, sizing, costs) | ✅ all run on real data, all causal |
| 3 scalping strategies (London breakout, Bollinger/RSI reversion, momentum burst) | ✅ mechanics on synthetic M1 · **no results: needs intraday bid/ask data** |
| Target-weight engine + event-driven engine (shared fill model & ledger with P4) | ✅ exactness tests |
| Costs: spread (measured/assumed/session), slippage (fixed + ATR), commission (IBKR schedule) | ✅ |
| IS/OOS, walk-forward, Monte Carlo (block bootstrap), sensitivity, robustness (2×/3× spread, slippage, delay, per-year) | ✅ |
| Overfitting: PBO (CSCV), Deflated Sharpe, parameter stability, "too good to be true" guard | ✅ |
| Regime breakdown, research decision rules, Markdown/JSON reports, DB persistence, reproducibility (data hash) | ✅ |
| Statistics: ADF/KPSS, Engle-Granger, Johansen, Ljung-Box, ARCH-LM, GARCH(1,1) MLE, Hurst, half-life | ✅ |
| ML: linear, logistic, RF, GBM, XGBoost, LightGBM, SVM, k-means & HMM regimes, Q-learning; purged WF CV with embargo | ✅ |
| LSTM | ⏳ code present, **not run** (PyTorch not installed); reports `NOT_RUN` |
| Portfolio: mean-variance, min-variance, risk parity (ERC), vol targeting, correlation clustering, dynamic allocation | ✅ |
| Strategy ranking engine | ✅ |
| QuantConnect LEAN export | ⏳ not implemented (see ARCHITECTURE for rationale) |

### P3 Signal Engine
| Feature | Status |
|---|---|
| MTF features (M1/M5/M15/H1 or D1/W1) without look-ahead, pivots, structure, S/R levels | ✅ |
| 4 independent engines, consensus evaluation | ✅ |
| NO-TRADE engine (spread cap/abnormal, cost/ATR, vol extremes, regime instability, session, market closed, stale data, news, risk state) | ✅ |
| Grading STRONG/MODERATE/WEAK/INVALID/NO_TRADE, heuristic score vs empirical OOS stats, ranking | ✅ |
| Calibration & outcome evaluation, signal history, persistence, audit, bus | ✅ |
| Notifications of signals | ✅ via P6 alert router |

### P4 Execution
| Feature | Status |
|---|---|
| OMS: signature verification, approved-size cap, duplicate prevention, cancel/modify, reconciliation, emergency shutdown | ✅ |
| Simulated broker (bar mode) + paper broker (quote mode): SL/TP/trailing, gaps, slippage | ✅ |
| Connection watchdog: disconnect → block → reconnect with backoff → reconcile → restore | ✅ (simulated disconnect) |
| Live trading guard (two keys, expiry, checklist, limits fingerprint) | ✅ blocks by default (tested) |
| OANDA v20 broker | ✅ request bodies (schema) · 🔑 untested live/practice |
| IBKR broker (bracket orders) | 🔑 untested |

### P5 Risk
| Feature | Status |
|---|---|
| 16 pre-trade checks incl. auto-downsizing, correlation, currency exposure, VaR budget | ✅ |
| Breach procedure (block → alert → record → reconcile → safe shutdown), no liquidation unless policy tested | ✅ order verified |
| VaR/CVaR historical, parametric, Monte Carlo (Student-t); historical stress; hypothetical scenarios | ✅ |
| Strategy suspension, kill switch, human reset | ✅ |

### P6 Terminal & modules
| Feature | Status |
|---|---|
| FastAPI gateway (17 routes), WebSocket, OpenAPI, token auth | ✅ |
| 7 dashboards (React/TS, Lightweight Charts), responsive | ✅ screenshots checked |
| Telegram alerts (dedup, rate limit), console fallback, 7 trigger types | ✅ mock transport · 🔑 real bot untested |
| Reports: daily trading, daily risk, weekly strategy, monthly performance, strategy validation → JSON/MD/XLSX/PDF | ✅ |
| Audit trail: hash chain, decision reconstruction | ✅ both DBs |

## Bugs found and fixed during the build (all caught by tests or validation)

1. **Look-ahead in vendor data** — Yahoo FX "close" is a start-of-day snapshot; H/L occur after it. Produced a fake ML Sharpe ≈ 2. Fixed by detection + causal rebuild in P1, guard rails in P2.
2. **Bad print** — AUDUSD 2022-10-10 open 0.7362 (market ≈ 0.64): spike repair added.
3. **NaN slippage** — `(atr or 0.0)` returned NaN (NaN is truthy) → NaN exit prices. Fixed in the shared fill model.
4. **Audit chain on PostgreSQL** — DB returned timestamps in the session time zone (America/New_York) → hashes differed → false "tampering". Fixed by canonical UTC hashing; only visible on the real PostgreSQL test.
5. **Historical-mode fills** — market orders filled at the bar close instead of the next open (look-ahead in simulation). Fixed in the simulated broker.
6. **Audit correlation** — fills and orders used different correlation ids, so one decision could not be reconstructed. Unified on the signal id.
7. **Float noise** — risk sizing produced 99,999 units instead of 100,000; tolerance added (engine + risk).
8. Pandas 3 copy-on-write read-only arrays; statsmodels future-API warnings; dataclass mutable default; emergency-stop formatting of `None`.

## Known limitations

* **No intraday or bid/ask data** yet → scalping strategies and scalping-profile signals have no research results; all costs on daily data use ASSUMED spreads.
* Rebuilt Yahoo bars: close-to-close is exact, but the vendor's high/low window only matches the snapshot interval ~80% of the time → H/L-based results (breakouts, stops) remain approximate.
* Carry/swap financing not modelled (affects multi-day FX holding returns, especially momentum).
* No consolidated FX volume: VWAP strategy runs as a TWAP proxy on Yahoo data.
* Signal features are recomputed over a rolling 600-bar window each bar (~40 ms/bar/symbol): fine live, slow for multi-year M1 replays — incremental features are a planned optimisation.
* Broker adapters (OANDA, IBKR), live feeds, Telegram, Dukascopy/ForexFactory downloads were **not executed** against the real services (no credentials / no outbound network in the build environment).
* TimescaleDB-specific paths and Docker images were not executed here.
* Single-account, single-currency (USD default; CAD supported via conversion) ledger; no multi-account allocation.

## Remaining tasks (prioritised)

1. Download 6–12 months of Dukascopy ticks for the 7 core pairs → M1 bid/ask bars; rerun research including scalping strategies.
2. Open an OANDA practice account; run `tests/integration` against it (add your token) and a 4-week paper session.
3. Re-validate `stat_arb` and the USDJPY trend engines on bid/ask data; add carry.
4. Incremental feature computation for M1 replays; LEAN export; PyTorch LSTM run.
5. Scheduled jobs (daily reports + calendar refresh) and automated nightly DB backups.
