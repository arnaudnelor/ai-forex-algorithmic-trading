# Strategy research report - Open-range volatility breakout (Williams-style) (`volatility_breakout`)

**Decision: INCONCLUSIVE**  
Run `bt_d1fb4a5e2bba4375` - 2026-12-05T21:37:08.092836+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
A move of more than k times the previous bar's range away from the open signals directional order flow that tends to continue for the rest of the bar.

## Mathematical formulation
`Buy-stop at O_{t+1} + k*R_t, sell-stop at O_{t+1} - k*R_t (R_t = H_t - L_t). First touch wins (OCO approximated: one order per side, cancel at bar end). SL = 1 ATR, TP = R x SL, exit after 1 bar.`

## Rules
- **Entry:** Stop orders placed relative to the next bar's open; valid for one bar.
- **Exit:** TP, SL or time exit at the next bar's open.
- **Stop-loss:** sl_atr x ATR.
- **Position sizing:** Fixed fractional risk at the stop.
- **Transaction costs:** Fills at bid/ask (measured spread or the instrument's ASSUMED spread) + slippage; STOP entries get extra ATR-proportional slippage; stop-outs that gap fill at the worse open; SL assumed before TP inside one bar.
- **Data requirements:** OHLC.

Chosen parameters (optimised on in-sample only): `{'k': 0.4, 'atr_n': 14, 'sl_atr': 1.0, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 1}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 62.11% | 9.45% |
| CAGR | 14.85% | 6.20% |
| Volatility (ann.) | 10.92% | 11.60% |
| Sharpe | 1.32 | 0.58 |
| Sortino | 2.22 | 0.91 |
| Max drawdown | -9.82% | -8.18% |
| Profit factor | 1.17 | 1.06 |
| Win rate | 53.52% | 51.53% |
| Expectancy / trade | 20.91 | 7.55 |
| Avg win | 269.98 | 263.09 |
| Avg loss | -265.86 | -264.14 |
| Trades | 2971.00 | 1306.00 |
| Turnover (x equity / yr) | 1190.92 | n/a |
| Transaction costs | 38006.80 | 17838.08 |

## Walk-forward analysis
Positive OOS folds: 75.00% - parameter stability: 100.00% - stitched OOS Sharpe 0.65, return 11.30%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'k': 0.4, 'atr_n': 14, 'sl_atr': 1.0, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 1}` | 1.7 | 1.515 | 5.49% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'k': 0.4, 'atr_n': 14, 'sl_atr': 1.0, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 1}` | 1.606 | 1.389 | 7.72% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'k': 0.4, 'atr_n': 14, 'sl_atr': 1.0, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 1}` | 1.737 | -1.45 | -6.59% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'k': 0.4, 'atr_n': 14, 'sl_atr': 1.0, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 1}` | 1.052 | 1.145 | 4.55% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.00
- Deflated Sharpe Ratio (prob. true SR > luck): 0.00
- Parameter stability (configs >= 50% of best Sharpe): 33.33%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -13.17% / 9.41% / 38.28%
- Max drawdown p5/p50/p95: -21.15% / -11.41% / -6.37%
- Probability of loss: 26.00%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 1.09 | 77.07% |
| spread_x2 | 0.26 | 11.78% |
| spread_x3 | -0.67 | -32.68% |
| slippage_plus_0.5pip | 0.53 | 29.81% |

Return by calendar year: {'2021': 0.0084, '2022': 0.2537, '2023': 0.2379, '2024': 0.1506, '2025': -0.0237, '2026': 0.0072}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | 1.37 | 0.36 |
| RANGING | 548 | 8.83 | 2.16 |
| TRENDING_DOWN | 112 | -4.69 | -0.94 |
| TRENDING_UP | 116 | 2.82 | 0.88 |
| UNKNOWN | 34 | -1.49 | -0.53 |
| VOLATILE | 226 | 4.75 | 0.89 |

## Research decision
**INCONCLUSIVE**

- PASS: OOS Sharpe 0.58 >= 0.5
- PASS: 1306 OOS trades
- PASS: 75% positive WF folds
- PASS: PBO 0.0
- FAIL: DSR 3.713623466802972e-06 < 0.9
- PASS: survives 2x spread (Sharpe 0.26)
- PASS: MC 5th pct drawdown -21.1%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
- Orders rejected by engine constraints: {'max_open_positions': 130}
