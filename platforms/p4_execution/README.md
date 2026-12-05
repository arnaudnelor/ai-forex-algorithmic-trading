# P4 — Algorithmic Trading Execution (`qexec`)

Order manager (signed-risk verification, duplicate prevention, cancel/modify, reconciliation, emergency shutdown), simulated broker for historical simulation and paper trading, OANDA v20 and IBKR adapters (credentials required, untested live), live-trading guard (disabled by default), connection watchdog, execution engine linking signals, risk and brokers.

## Install
`pip install -e platforms/p4_execution` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
Modes: SIMULATION (bars) · PAPER (quotes) · LIVE (guarded, off)

## Test
`pytest platforms/p4_execution/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
