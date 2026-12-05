# P3 — Forex Signal Engine (`qsignals`)

Causal multi-timeframe features (scalping: M1/M5/M15/H1; swing: D1/W1), four independent engines (trend pullback, breakout, mean reversion, momentum), NO-TRADE engine, grading and ranking based on validated out-of-sample statistics, outcome evaluation & calibration, streaming runtime that persists, audits and publishes signals.

## Install
`pip install -e platforms/p3_signal_engine` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
`SignalService(cfg=SignalConfig(profile='scalping')).latest('EURUSD', m1_bars)`

## Test
`pytest platforms/p3_signal_engine/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
