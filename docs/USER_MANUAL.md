# User & operating manual

## 1. Installation

### Windows (recommended for you: Anaconda is already installed)
```powershell
conda create -n quantforge python=3.12 -y
conda activate quantforge
cd C:\path\to\quantforge
pip install -e packages/qcore[postgres,redis] -e platforms/p1_market_intel -e platforms/p5_risk -e platforms/p2_research_lab -e platforms/p3_signal_engine -e platforms/p4_execution -e platforms/p6_terminal
pip install -r requirements-dev.txt
copy .env.example .env
python -c "import secrets;print(secrets.token_hex(32))"   # paste into QF_RISK_SIGNING_KEY in .env
python -m pytest packages/qcore/tests platforms -q          # expect: all passed
```
SQLite (`data/quantforge.db`) is used by default — no database server needed. For PostgreSQL/TimescaleDB set
`QF_DATABASE_URL` in `.env` (see `.env.example`) or use Docker (section 8).

### Linux / macOS
`make install && make test`

## 2. Daily operation

| Task | Command |
|---|---|
| Start the terminal | `qterminal serve` → http://127.0.0.1:8000 (add `--replay` to run the historical simulation at start) |
| Import new daily CSVs | `qmarket ingest-yahoo data/raw/yahoo_daily` (validation + automatic repair; see Market → Data quality) |
| Download intraday ticks (free) | `qmarket dukascopy EURUSD 2025-06-02 2025-06-30` (stores validated M1 bid/ask bars; add `--store-ticks` to keep ticks) |
| Refresh the economic calendar | `qmarket calendar-ff` (or `qmarket calendar-csv config/calendar.example.csv`) |
| Data quality summary | `qmarket quality` |
| Full research programme | `python scripts/run_research.py` → `reports/research/*.md` |
| End-to-end acceptance run | `python scripts/run_e2e.py` → `reports/E2E_RESULT.md` |
| Reports | generated after every simulation in `reports/generated/` (JSON, Markdown, Excel, PDF); downloadable via `/api/reports` |

## 3. Reading the dashboards

* **Market** – prices, bid/ask, spread (badge says *measured* or *assumed*), ATR, volatility percentile, regime,
  currency strength, correlations, economic calendar, data-quality scores and repairs.
* **Signals** – latest signal per pair ranked. *Score* is a heuristic agreement score, **not** a probability.
  *OOS win% (n)* comes from validated out-of-sample statistics; "unvalidated" engines can never be better than WEAK.
  Click **explain** for the rationale, score components, all candidate engines and no-trade checks.
* **Execution** – account, open positions with stops/targets, pending orders, fills with slippage/commission/spread cost, trade history.
* **Performance** – equity curve, Sharpe, Sortino, drawdown, profit factor, win rate, daily/weekly/monthly P&L, per strategy.
* **Risk** – state (NORMAL / ENTRIES_BLOCKED / HALTED), daily loss vs limit, drawdown vs limit, exposures by currency and
  position, VaR/CVaR (historical, parametric, Monte Carlo), scenario shocks, worst historical windows, incidents, limits.
* **Strategy Lab** – latest validated results per strategy, decision and reasons, ranking, strategy specifications; re-run a study.
* **System** – health of database, bus, data feed, execution, risk, robot, notifications, live-trading guard, audit-chain
  verification; live event stream; run a simulation; emergency shutdown.

## 4. Getting intraday data for scalping research
1. `qmarket dukascopy EURUSD 2025-01-06 2025-06-27` (repeat per pair; downloads are cached in `data/raw/dukascopy`).
2. Check `qmarket quality` — every dataset must PASS.
3. Run research with `python scripts/run_research.py --timeframe M1` — the scalping strategies run only on M1/M5.
4. Run the signal engine with the scalping profile: `Ecosystem(profile="scalping")` (see `qterminal/ecosystem.py`).
Dukascopy data is for personal use — check their terms before redistributing.

## 5. Paper trading with OANDA (practice account, free)
1. Create a practice account at OANDA, generate an API token in the hub.
2. Put `QF_OANDA_TOKEN`, `QF_OANDA_ACCOUNT_ID`, `QF_OANDA_ENVIRONMENT=practice` in `.env`.
3. First run the adapter checks against practice: `qmarket oanda-candles EURUSD M1 2025-06-02 2025-06-03`.
4. The OANDA adapters were written from the public documentation and **have not yet been exercised against OANDA**;
   watch the first session closely (System page, audit trail) and report any mismatch.

## 6. Telegram alerts
1. Talk to @BotFather → `/newbot` → copy the token into `QF_TELEGRAM_BOT_TOKEN`.
2. Send any message to your bot, open `https://api.telegram.org/bot<TOKEN>/getUpdates`, copy `chat.id` into `QF_TELEGRAM_CHAT_ID`.
3. Restart the terminal; the System page shows `telegram: configured`. Alerts: STRONG/MODERATE signals, abnormal
   spread, upcoming high-impact news, risk-limit breaches (incl. daily loss), robot/feed/broker disconnections,
   reconciliation mismatches. Duplicates are suppressed for 5 minutes; at most 12 non-critical alerts per minute.

## 7. Emergency procedures
* **Emergency stop** (Risk or System page, or `POST /api/risk/emergency-stop`): blocks entries, cancels pending
  orders, reconciles, keeps existing positions with their protective stops. Flattening only happens if you pass
  `flatten: true` or configure `liquidation_policy: flatten` **and** `liquidation_policy_tested: true`.
* **Automatic breaches** follow the same procedure: block → alert → record incident → reconcile → safe shutdown.
* **Resume**: Risk page → *Reset…* (enter your name; logged in the audit trail). Investigate the incident first.
* **Broker disconnect**: the watchdog blocks entries, reconnects with backoff, reconciles, then restores.
* **Audit**: System page shows chain verification; `GET /api/audit/<signal_id>` reconstructs a decision end-to-end.

## 8. Docker deployment (PostgreSQL/TimescaleDB + Redis)
```bash
cp .env.example .env   # set QF_DB_PASSWORD, QF_RISK_SIGNING_KEY, QF_API_TOKEN
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
docker compose -f deploy/docker-compose.yml --profile backup run --rm backup     # pg_dump to ./backups
```
The API is published on 127.0.0.1:8000 only; put a TLS reverse proxy in front before accessing it from your phone.
(The compose file validates; the images were not built in the build environment — report any issue.)

## 9. The path to live trading (deliberately hard)
1. A strategy reaches `CANDIDATE_FOR_PAPER_TRADING` on **bid/ask** data (Strategy Lab).
2. ≥ 20 trading days of paper trading on a broker practice account with acceptable slippage.
3. Emergency shutdown tested on the practice account; risk limits reviewed in `config/risk_limits.yaml`.
4. Copy `config/live_authorization.example.yaml` → `config/live_authorization.yaml`, fill it truthfully (validity ≤ 30 days,
   `risk_limits_sha256` of your current limits), set `QF_LIVE_TRADING_ENABLED=true`. Any change to the limits voids it.
5. Start with minimum size. The guard is re-checked on every live order.
