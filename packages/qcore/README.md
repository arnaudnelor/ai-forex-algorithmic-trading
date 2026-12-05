# qcore — shared core

Domain models (Signal, OrderIntent, RiskDecision, Order, Fill, Position, ClosedTrade), instrument registry (add pairs in code or `config/instruments.yaml`), FX conversion & pip maths, cost model, conservative fill simulator, ledger, performance & overfitting metrics (PSR/DSR), DB schema + repository (SQLite/PostgreSQL/TimescaleDB), event bus (in-memory/Redis), hash-chained audit trail, HMAC risk-decision signing, settings, logging with secret redaction.

## Install
`pip install -e packages/qcore` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
—

## Test
`pytest packages/qcore/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
