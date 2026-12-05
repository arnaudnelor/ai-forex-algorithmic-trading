# P2 — Quantitative Research & Backtesting Lab (`qresearch`)

Strategy templates and 13 strategies (10 required + 3 scalping), target-weight and event-driven engines, validation (IS/OOS, walk-forward, Monte Carlo, sensitivity, robustness, PBO, DSR, regimes), decision rules, Markdown/JSON reports, statistics toolkit (stationarity, cointegration, GARCH...), ML framework with purged CV, portfolio construction, strategy ranking.

## Install
`pip install -e platforms/p2_research_lab` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
`python scripts/run_research.py` · in Python: `ResearchLab(repo, 'out').study('stat_arb', data, StudyConfig())`

## Test
`pytest platforms/p2_research_lab/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
