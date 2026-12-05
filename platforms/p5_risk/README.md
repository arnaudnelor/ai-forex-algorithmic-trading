# P5 — Quantitative Risk Management (`qrisk`)

Independent risk engine: 16 pre-trade checks with HMAC-signed decisions, configurable limits (`config/risk_limits.example.yaml`), surveillance with the predefined breach procedure, kill switch, strategy suspension, VaR/CVaR (historical, parametric, Monte Carlo t), historical stress tests, scenario shocks, exposures, risk contributions.

## Install
`pip install -e platforms/p5_risk` (installs `qcore` and sibling dependencies when installed from the repository root - see the root README).

## Run
Limits fingerprint: `python -c "from qrisk.limits import RiskLimits;print(RiskLimits().fingerprint())"`

## Test
`pytest platforms/p5_risk/tests`

See [DEVELOPMENT_LOG.md](../../DEVELOPMENT_LOG.md) for tested vs untested features and [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) for how this platform fits the ecosystem.
