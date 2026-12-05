# Strategy research report - Time-Series Momentum (`momentum`)

**Decision: REJECT**  
Run `bt_398abb9d1e95490c` - 2026-12-05T21:37:15.958795+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
An instrument's own past return over 1-12 months predicts its future return (Moskowitz, Ooi & Pedersen 2012).

## Mathematical formulation
`r_t^{(L)} = ln(P_{t-skip}/P_{t-skip-L});  w_t = sign(r_t^{(L)}) * min(sigma*/sigma_hat_t, 3) / N`

## Rules
- **Entry:** Long if trailing L-bar return > 0, short if < 0.
- **Exit:** Re-evaluated every bar; flips with the sign of trailing return.
- **Stop-loss:** None (vol targeting + portfolio risk engine).
- **Position sizing:** Volatility targeting, 1/N.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** Close prices, >= L+skip+20 bars.

Chosen parameters (optimised on in-sample only): `{'lookback': 250, 'skip': 5, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 6.64% | -3.29% |
| CAGR | 1.86% | -2.21% |
| Volatility (ann.) | 4.67% | 5.08% |
| Sharpe | 0.42 | -0.41 |
| Sortino | 0.60 | -0.57 |
| Max drawdown | -7.05% | -5.03% |
| Profit factor | 1.55 | 0.54 |
| Win rate | 46.84% | 37.89% |
| Expectancy / trade | 39.73 | -43.01 |
| Avg win | 240.09 | 131.76 |
| Avg loss | -136.77 | -149.65 |
| Trades | 158.00 | 95.00 |
| Turnover (x equity / yr) | 20.11 | n/a |
| Transaction costs | 760.31 | 508.45 |

## Walk-forward analysis
Positive OOS folds: 0.00% - parameter stability: 75.00% - stitched OOS Sharpe -0.90, return -7.80%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'lookback': 250, 'skip': 5, 'target_vol': 0.08}` | 0.608 | -2.726 | -5.60% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'lookback': 20, 'skip': 0, 'target_vol': 0.08}` | -0.085 | -0.094 | -0.33% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'lookback': 20, 'skip': 0, 'target_vol': 0.08}` | -0.21 | -0.432 | -0.94% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'lookback': 20, 'skip': 0, 'target_vol': 0.08}` | -0.277 | -0.569 | -1.11% |

## Overfitting diagnostics
- Configurations tried: 8
- Probability of Backtest Overfitting (CSCV): 0.62
- Deflated Sharpe Ratio (prob. true SR > luck): 0.12
- Parameter stability (configs >= 50% of best Sharpe): 12.50%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -11.76% / -3.16% / 5.87%
- Max drawdown p5/p50/p95: -14.00% / -7.62% / -3.83%
- Probability of loss: 73.40%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 0.15 | 3.14% |
| spread_x2 | 0.12 | 2.21% |
| spread_x3 | 0.08 | 1.28% |
| slippage_plus_0.5pip | 0.13 | 2.53% |
| execution_delay_1bar | 0.10 | 1.87% |

Return by calendar year: {'2021': 0.0, '2022': 0.0856, '2023': -0.005, '2024': -0.0171, '2025': -0.015, '2026': -0.0138}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | -0.76 | -0.60 |
| RANGING | 548 | 1.91 | 1.08 |
| TRENDING_DOWN | 112 | -0.08 | -0.07 |
| TRENDING_UP | 116 | -1.42 | -0.88 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | -1.37 | -0.48 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -0.41 < 0.5
- PASS: 95 OOS trades
- FAIL: walk-forward positive folds 0.0
- FAIL: PBO 0.6150793650793651 > 0.5 (selection likely overfit)
- FAIL: DSR 0.12032711743646946 < 0.9
- PASS: survives 2x spread (Sharpe 0.12)
- PASS: MC 5th pct drawdown -14.0%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
