# P1 — Quantitative Market Intelligence (`qmarket`)

Ingestion adapters (Yahoo/generic CSV, Dukascopy ticks, OANDA v20, IBKR via ib_async), economic calendar (ForexFactory JSON, CSV), data validation (14 checks) with cleaning, spike repair and snapshot-close rebuild, storage, analytics (sessions, volatility, currency strength, correlation, regime detection, derived crosses), real-time engine (spread monitor, bar aggregator, reconnect).

## Install
`pip install -e platforms/p1_market_intel` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
`qmarket ingest-yahoo <folder>` · `qmarket dukascopy EURUSD 2025-01-06 2025-01-10` · `qmarket calendar-ff` · `qmarket quality` · `qmarket oanda-candles EURUSD M1 <start> <end>`

## Test
`pytest platforms/p1_market_intel/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
