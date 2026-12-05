# Strategy research report - Donchian Trend Following (Turtle-style) (`trend_following`)

**Decision: REJECT**  
Run `bt_f0f753ba0f144810` - 2026-12-05T21:36:24.767357+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
Breaks of multi-month price extremes mark the start of persistent moves; holding until a shorter opposite extreme is broken captures fat right-tail trends while cutting losers.

## Mathematical formulation
`Long if C_t > max(H_{t-N_e..t-1}); exit long if C_t < min(L_{t-N_x..t-1}); symmetric short. w_t = state_t * min(sigma*/sigma_hat_t, 3) / N`

## Rules
- **Entry:** Close breaks the prior N_entry-bar high (long) or low (short).
- **Exit:** Close breaks the prior N_exit-bar low (long exit) or high (short exit).
- **Stop-loss:** Implicit channel stop (N_exit channel).
- **Position sizing:** Volatility targeting per instrument, 1/N across pairs.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** OHLC bars, >= entry_n+20 bars.

Chosen parameters (optimised on in-sample only): `{'entry_n': 20, 'exit_n': 10, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | -5.78% | -3.70% |
| CAGR | -1.69% | -2.48% |
| Volatility (ann.) | 4.69% | 4.60% |
| Sharpe | -0.34 | -0.52 |
| Sortino | -0.48 | -0.72 |
| Max drawdown | -8.81% | -7.12% |
| Profit factor | 0.77 | 0.71 |
| Win rate | 34.47% | 35.29% |
| Expectancy / trade | -29.35 | -40.57 |
| Avg win | 279.72 | 276.17 |
| Avg loss | -191.89 | -213.34 |
| Trades | 206.00 | 85.00 |
| Turnover (x equity / yr) | 23.22 | n/a |
| Transaction costs | 729.29 | 361.31 |

## Walk-forward analysis
Positive OOS folds: 25.00% - parameter stability: 100.00% - stitched OOS Sharpe -0.61, return -4.42%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'entry_n': 20, 'exit_n': 10, 'target_vol': 0.08}` | -0.121 | -0.251 | -0.46% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'entry_n': 20, 'exit_n': 10, 'target_vol': 0.08}` | -0.038 | 0.294 | 0.59% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'entry_n': 20, 'exit_n': 10, 'target_vol': 0.08}` | 0.057 | -1.268 | -2.17% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'entry_n': 20, 'exit_n': 10, 'target_vol': 0.08}` | -0.236 | -1.674 | -2.46% |

## Overfitting diagnostics
- Configurations tried: 7
- Probability of Backtest Overfitting (CSCV): 0.60
- Deflated Sharpe Ratio (prob. true SR > luck): 0.14
- Parameter stability (configs >= 50% of best Sharpe): 0.00%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -10.08% / -3.84% / 2.84%
- Max drawdown p5/p50/p95: -11.65% / -6.77% / -3.59%
- Probability of loss: 82.90%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | -0.40 | -9.32% |
| spread_x2 | -0.44 | -10.12% |
| spread_x3 | -0.47 | -10.91% |
| slippage_plus_0.5pip | -0.42 | -9.86% |
| execution_delay_1bar | -0.41 | -9.67% |

Return by calendar year: {'2021': -0.02, '2022': -0.0035, '2023': 0.0132, '2024': -0.021, '2025': -0.0541, '2026': -0.0104}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | -4.47 | -3.14 |
| RANGING | 548 | -2.22 | -1.33 |
| TRENDING_DOWN | 112 | 8.10 | 3.90 |
| TRENDING_UP | 116 | 4.28 | 2.41 |
| UNKNOWN | 34 | 1.66 | 1.54 |
| VOLATILE | 226 | 0.01 | 0.00 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -0.52 < 0.5
- PASS: 85 OOS trades
- FAIL: walk-forward positive folds 0.25
- FAIL: PBO 0.5992063492063492 > 0.5 (selection likely overfit)
- FAIL: DSR 0.1433060017263485 < 0.9
- FAIL: edge disappears at 2x spread (Sharpe -0.44)
- PASS: MC 5th pct drawdown -11.6%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
