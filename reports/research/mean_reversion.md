# Strategy research report - Z-score Mean Reversion with trend filter (`mean_reversion`)

**Decision: REJECT**  
Run `bt_779535f8c7d44e7c` - 2026-12-05T21:36:22.446089+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
In non-trending conditions, short-horizon deviations from a moving average are partly liquidity-driven and revert; the efficiency-ratio filter avoids fading genuine trends.

## Mathematical formulation
`z_t = (P_t - SMA_n(P)_t)/sd_n(P)_t; enter -sign(z) when |z| > z_in and ER_20 < ER_max; exit when |z| < z_out.`

## Rules
- **Entry:** z < -z_in -> long; z > z_in -> short; only if efficiency ratio below threshold (ranging market).
- **Exit:** |z| < z_out.
- **Stop-loss:** None in this template; the event-driven variant adds an ATR stop.
- **Position sizing:** Vol targeting, 1/N.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** Close prices.

Chosen parameters (optimised on in-sample only): `{'lookback': 40, 'entry_z': 2.5, 'exit_z': 0.5, 'max_er': 0.35, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 2.90% | 0.95% |
| CAGR | 0.82% | 0.63% |
| Volatility (ann.) | 1.30% | 1.78% |
| Sharpe | 0.63 | 0.36 |
| Sortino | 0.97 | 0.49 |
| Max drawdown | -1.66% | -2.25% |
| Profit factor | 1.76 | 1.18 |
| Win rate | 71.11% | 76.00% |
| Expectancy / trade | 66.03 | 22.11 |
| Avg win | 214.44 | 191.91 |
| Avg loss | -299.29 | -515.59 |
| Trades | 45.00 | 25.00 |
| Turnover (x equity / yr) | 4.56 | n/a |
| Transaction costs | 150.67 | 94.47 |

## Walk-forward analysis
Positive OOS folds: 75.00% - parameter stability: 75.00% - stitched OOS Sharpe 0.25, return 0.64%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'lookback': 40, 'entry_z': 2.5, 'exit_z': 0.5, 'max_er': 0.35, 'target_vol': 0.08}` | 0.798 | 0.97 | 0.47% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'lookback': 40, 'entry_z': 2.5, 'exit_z': 0.5, 'max_er': 0.35, 'target_vol': 0.08}` | 1.093 | 0.168 | 0.10% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'lookback': 40, 'entry_z': 2.5, 'exit_z': 0.5, 'max_er': 0.35, 'target_vol': 0.08}` | 0.768 | -0.451 | -0.47% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'lookback': 20, 'entry_z': 2.5, 'exit_z': 0.5, 'max_er': 0.35, 'target_vol': 0.08}` | 0.881 | 2.273 | 0.55% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.59
- Deflated Sharpe Ratio (prob. true SR > luck): 0.53
- Parameter stability (configs >= 50% of best Sharpe): 44.44%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -2.37% / 1.07% / 4.26%
- Max drawdown p5/p50/p95: -3.84% / -1.90% / -0.83%
- Probability of loss: 29.10%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 0.53 | 3.87% |
| spread_x2 | 0.50 | 3.67% |
| spread_x3 | 0.47 | 3.46% |
| slippage_plus_0.5pip | 0.51 | 3.73% |
| execution_delay_1bar | 0.43 | 3.10% |

Return by calendar year: {'2021': 0.0005, '2022': 0.0036, '2023': 0.0095, '2024': 0.0106, '2025': 0.0087, '2026': 0.0052}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | 1.16 | 2.08 |
| RANGING | 548 | 0.38 | 0.81 |
| TRENDING_DOWN | 112 | -1.04 | -1.58 |
| TRENDING_UP | 116 | -0.08 | -0.21 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | -0.01 | -0.01 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe 0.36 < 0.5
- FAIL: only 25 OOS trades (< 30): statistically meaningless
- PASS: 75% positive WF folds
- FAIL: PBO 0.5912698412698413 > 0.5 (selection likely overfit)
- FAIL: DSR 0.5262350564913686 < 0.9
- PASS: survives 2x spread (Sharpe 0.50)
- PASS: MC 5th pct drawdown -3.8%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
