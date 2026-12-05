# Strategy research report - Cointegration pairs trading (Engle-Granger) (`pairs_trading`)

**Decision: REJECT**  
Run `bt_755439d6284c42ce` - 2026-12-05T21:37:13.548755+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
Two pairs driven by common fundamentals (e.g. AUD and NZD vs USD) share a stationary linear combination; deviations of that spread revert.

## Mathematical formulation
`On a rolling formation window: ln A = a + b ln B + u; ADF test on u (p < p_max required). z_t = (u_t - mean)/sd; long spread (A, short b*B) when z < -z_in, short when z > z_in, exit |z| < z_out.`

## Rules
- **Entry:** |z| > entry_z AND spread stationary per ADF on the formation window (re-tested every retest_every bars).
- **Exit:** |z| < exit_z or cointegration test fails at re-test.
- **Stop-loss:** Trading disabled when ADF p-value exceeds threshold (structural break guard).
- **Position sizing:** Leg A vol-targeted; leg B = -b x leg A notional (hedge ratio).
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread. Two legs => double spread cost per round trip.
- **Data requirements:** Two pairs with overlapping close history >= formation + 20.

Chosen parameters (optimised on in-sample only): `{'leg_a': 'AUDUSD', 'leg_b': 'NZDUSD', 'formation': 250, 'entry_z': 2.5, 'exit_z': 0.5, 'adf_pvalue': 0.1, 'retest_every': 20, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 0.45% | -0.05% |
| CAGR | 0.13% | -0.03% |
| Volatility (ann.) | 0.48% | 0.07% |
| Sharpe | 0.27 | -0.45 |
| Sortino | 0.40 | -0.50 |
| Max drawdown | -0.82% | -0.09% |
| Profit factor | 2.27 | 0.54 |
| Win rate | 50.00% | 50.00% |
| Expectancy / trade | 112.66 | -24.16 |
| Avg win | 402.31 | 57.31 |
| Avg loss | -176.98 | -105.62 |
| Trades | 4.00 | 2.00 |
| Turnover (x equity / yr) | 0.63 | n/a |
| Transaction costs | 33.71 | 11.66 |

## Walk-forward analysis
Positive OOS folds: 0.00% - parameter stability: 25.00% - stitched OOS Sharpe -0.26, return -0.07%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'leg_a': 'AUDUSD', 'leg_b': 'NZDUSD', 'formation': 250, 'entry_z': 2.5, 'exit_z': 0.5, 'adf_pvalue': 0.1, 'retest_every': 20, 'target_vol': 0.08}` | 0.325 | 0.0 | 0.00% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'leg_a': 'AUDUSD', 'leg_b': 'NZDUSD', 'formation': 250, 'entry_z': 1.5, 'exit_z': 0.5, 'adf_pvalue': 0.1, 'retest_every': 20, 'target_vol': 0.08}` | -0.147 | 0.0 | 0.00% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'leg_a': 'AUDUSD', 'leg_b': 'NZDUSD', 'formation': 120, 'entry_z': 2.5, 'exit_z': 0.5, 'adf_pvalue': 0.1, 'retest_every': 20, 'target_vol': 0.08}` | 0.621 | -0.521 | -0.07% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'leg_a': 'AUDUSD', 'leg_b': 'NZDUSD', 'formation': 250, 'entry_z': 2.0, 'exit_z': 0.5, 'adf_pvalue': 0.1, 'retest_every': 20, 'target_vol': 0.08}` | 0.532 | 0.0 | 0.00% |

## Overfitting diagnostics
- Configurations tried: 6
- Probability of Backtest Overfitting (CSCV): 0.79
- Deflated Sharpe Ratio (prob. true SR > luck): 0.13
- Parameter stability (configs >= 50% of best Sharpe): 16.67%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -0.14% / -0.05% / 0.00%
- Max drawdown p5/p50/p95: -0.18% / -0.09% / 0.00%
- Probability of loss: 65.10%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 0.27 | 0.55% |
| spread_x2 | 0.25 | 0.52% |
| spread_x3 | 0.23 | 0.48% |
| slippage_plus_0.5pip | 0.26 | 0.53% |
| execution_delay_1bar | 0.01 | 0.02% |

Return by calendar year: {'2021': 0.0, '2022': 0.0045, '2023': 0.0, '2024': 0.0, '2025': 0.001, '2026': 0.0}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | 0.00 | 0.00 |
| RANGING | 548 | 0.04 | 0.58 |
| TRENDING_DOWN | 112 | 0.00 | 0.00 |
| TRENDING_UP | 116 | 0.00 | 0.00 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | 0.14 | 0.38 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -0.45 < 0.5
- FAIL: only 2 OOS trades (< 30): statistically meaningless
- FAIL: walk-forward positive folds 0.0
- FAIL: PBO 0.7896825396825397 > 0.5 (selection likely overfit)
- FAIL: DSR 0.12631089238647608 < 0.9
- PASS: survives 2x spread (Sharpe 0.25)
- PASS: MC 5th pct drawdown -0.2%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
