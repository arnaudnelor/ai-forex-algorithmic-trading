# Strategy research report - Volatility-compression channel breakout (`breakout`)

**Decision: REJECT**  
Run `bt_e8bc2fb515a24226` - 2026-12-05T21:36:42.164138+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
Ranges with compressed volatility store order imbalance; a close outside the prior N-bar range after compression starts an expansion move that outruns costs.

## Mathematical formulation
`squeeze_t = pct_rank(ATR_t) < q; long if squeeze_{t-1} and C_t > max(H_{t-N..t-1}); short symmetric. SL = entry -/+ k*ATR, TP = entry +/- R*k*ATR, time exit after M bars.`

## Rules
- **Entry:** Close outside the prior N-bar channel following a volatility squeeze; market order at next open.
- **Exit:** Take profit at R multiples of initial risk, or time exit after max_bars.
- **Stop-loss:** k x ATR from entry (initial risk = 1R).
- **Position sizing:** Fixed fractional: risk% of equity per trade at the stop, leverage-capped.
- **Transaction costs:** Fills at bid/ask (measured spread or the instrument's ASSUMED spread) + slippage; STOP entries get extra ATR-proportional slippage; stop-outs that gap fill at the worse open; SL assumed before TP inside one bar.
- **Data requirements:** OHLC (any timeframe).

Chosen parameters (optimised on in-sample only): `{'channel': 10, 'squeeze_pct': 0.35, 'atr_n': 14, 'sl_atr': 1.5, 'tp_r': 3.0, 'risk': 0.005, 'max_bars': 20}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | -8.03% | -14.97% |
| CAGR | -2.37% | -10.25% |
| Volatility (ann.) | 7.60% | 8.01% |
| Sharpe | -0.28 | -1.31 |
| Sortino | -0.40 | -1.82 |
| Max drawdown | -13.29% | -18.81% |
| Profit factor | 0.84 | 0.55 |
| Win rate | 34.38% | 25.27% |
| Expectancy / trade | -48.19 | -144.02 |
| Avg win | 750.12 | 702.37 |
| Avg loss | -466.36 | -430.30 |
| Trades | 192.00 | 91.00 |
| Turnover (x equity / yr) | 56.45 | n/a |
| Transaction costs | 1421.17 | 699.25 |

## Walk-forward analysis
Positive OOS folds: 0.00% - parameter stability: 50.00% - stitched OOS Sharpe -1.16, return -12.95%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'channel': 10, 'squeeze_pct': 0.35, 'atr_n': 14, 'sl_atr': 1.5, 'tp_r': 3.0, 'risk': 0.005, 'max_bars': 20}` | -0.3 | -0.586 | -1.54% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'channel': 10, 'squeeze_pct': 0.35, 'atr_n': 14, 'sl_atr': 1.5, 'tp_r': 3.0, 'risk': 0.005, 'max_bars': 20}` | -0.343 | -0.327 | -1.11% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'channel': 10, 'squeeze_pct': 0.35, 'atr_n': 14, 'sl_atr': 1.5, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 20}` | -0.515 | -3.93 | -9.44% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'channel': 20, 'squeeze_pct': 0.35, 'atr_n': 14, 'sl_atr': 1.5, 'tp_r': 2.0, 'risk': 0.005, 'max_bars': 20}` | -0.676 | -0.381 | -1.43% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.55
- Deflated Sharpe Ratio (prob. true SR > luck): 0.02
- Parameter stability (configs >= 50% of best Sharpe): 0.00%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -26.15% / -15.65% / -2.11%
- Max drawdown p5/p50/p95: -27.99% / -18.30% / -8.87%
- Probability of loss: 97.00%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | -0.60 | -21.70% |
| spread_x2 | -0.68 | -24.01% |
| spread_x3 | -0.77 | -26.49% |
| slippage_plus_0.5pip | -0.63 | -22.70% |

Return by calendar year: {'2021': 0.0096, '2022': 0.0061, '2023': -0.0466, '2024': -0.0337, '2025': -0.1592, '2026': -0.0049}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | -5.17 | -1.56 |
| RANGING | 548 | -5.00 | -1.69 |
| TRENDING_DOWN | 112 | 9.28 | 2.50 |
| TRENDING_UP | 116 | 1.42 | 0.45 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | 2.60 | 1.22 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -1.31 < 0.5
- PASS: 91 OOS trades
- FAIL: walk-forward positive folds 0.0
- FAIL: PBO 0.5476190476190477 > 0.5 (selection likely overfit)
- FAIL: DSR 0.01971963784734336 < 0.9
- FAIL: edge disappears at 2x spread (Sharpe -0.68)
- PASS: MC 5th pct drawdown -28.0%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
- Orders rejected by engine constraints: {'max_open_positions': 30}
