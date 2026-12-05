# P6 — Institutional Quant Trading Terminal (`qterminal`)

Ecosystem wiring of all platforms, FastAPI gateway + WebSocket (OpenAPI at /docs), React/TypeScript frontend with 7 dashboards (`frontend/`), Telegram alert router with dedup/rate limits, reporting engine (daily trading, daily risk, weekly strategy, monthly performance, strategy validation → JSON/MD/XLSX/PDF).

## Install
`pip install -e platforms/p6_terminal` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
`qterminal serve [--replay]` · `qterminal replay` · frontend dev: `cd frontend && npm run dev`

## Test
`pytest platforms/p6_terminal/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
