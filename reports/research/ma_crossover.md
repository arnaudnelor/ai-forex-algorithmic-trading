# Strategy research report - Moving Average Crossover (`ma_crossover`)

**Decision: REJECT**  
Run `bt_46f1e9aba7ae448b` - 2026-12-05T21:36:07.762035+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
FX returns exhibit weak positive autocorrelation at multi-week horizons (trend persistence driven by slow-moving macro flows), so the sign of a fast-minus-slow EMA predicts the sign of next-period returns.

## Mathematical formulation
`s_t = sign(EMA_fast(P)_t - EMA_slow(P)_t);  w_t = s_t * min(sigma* / sigma_hat_t, 3) / N`

## Rules
- **Entry:** Long when EMA_fast > EMA_slow, short when below (always in the market once warmed up).
- **Exit:** Position flips when the crossover reverses.
- **Stop-loss:** No price stop; risk is controlled by volatility targeting and the portfolio risk engine.
- **Position sizing:** Volatility targeting: sigma* annual per instrument, 20-bar realised vol, leverage cap 3x, 1/N across pairs.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** OHLC bars, >= slow+20 bars of history.

Chosen parameters (optimised on in-sample only): `{'fast': 50, 'slow': 200, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | -1.03% | -7.78% |
| CAGR | -0.30% | -5.26% |
| Volatility (ann.) | 4.72% | 5.42% |
| Sharpe | -0.04 | -0.97 |
| Sortino | -0.05 | -1.29 |
| Max drawdown | -13.59% | -8.38% |
| Profit factor | 0.71 | 0.14 |
| Win rate | 25.71% | 17.65% |
| Expectancy / trade | -102.06 | -364.07 |
| Avg win | 977.23 | 343.07 |
| Avg loss | -475.66 | -515.60 |
| Trades | 35.00 | 17.00 |
| Turnover (x equity / yr) | 8.56 | n/a |
| Transaction costs | 290.41 | 131.77 |

## Walk-forward analysis
Positive OOS folds: 50.00% - parameter stability: 75.00% - stitched OOS Sharpe 0.23, return 1.85%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'fast': 10, 'slow': 50, 'target_vol': 0.08}` | -0.068 | 0.023 | -0.00% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'fast': 10, 'slow': 50, 'target_vol': 0.08}` | -0.378 | 0.655 | 1.80% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'fast': 10, 'slow': 50, 'target_vol': 0.08}` | -0.334 | 0.453 | 0.98% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'fast': 20, 'slow': 50, 'target_vol': 0.08}` | -0.012 | -0.499 | -0.84% |

## Overfitting diagnostics
- Configurations tried: 8
- Probability of Backtest Overfitting (CSCV): 0.94
- Deflated Sharpe Ratio (prob. true SR > luck): 0.07
- Parameter stability (configs >= 50% of best Sharpe): 0.00%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -17.03% / -8.08% / 1.64%
- Max drawdown p5/p50/p95: -18.55% / -10.81% / -5.41%
- Probability of loss: 91.40%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | -0.33 | -8.33% |
| spread_x2 | -0.34 | -8.66% |
| spread_x3 | -0.36 | -9.00% |
| slippage_plus_0.5pip | -0.34 | -8.55% |
| execution_delay_1bar | -0.32 | -8.07% |

Return by calendar year: {'2021': 0.0087, '2022': 0.0726, '2023': -0.0503, '2024': -0.0722, '2025': -0.0294, '2026': -0.0093}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | -1.96 | -1.94 |
| RANGING | 548 | 0.99 | 0.52 |
| TRENDING_DOWN | 112 | -0.76 | -0.48 |
| TRENDING_UP | 116 | -3.23 | -1.92 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | -1.66 | -0.58 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -0.97 < 0.5
- FAIL: only 17 OOS trades (< 30): statistically meaningless
- FAIL: walk-forward positive folds 0.5
- FAIL: PBO 0.9365079365079365 > 0.5 (selection likely overfit)
- FAIL: DSR 0.06834331838505618 < 0.9
- FAIL: edge disappears at 2x spread (Sharpe -0.34)
- PASS: MC 5th pct drawdown -18.5%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
