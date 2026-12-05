# Strategy research report - Dual Momentum (relative + absolute), FX adaptation (`dual_momentum`)

**Decision: REJECT**  
Run `bt_536801e27d2f437d` - 2026-12-05T21:36:19.746686+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
Cross-sectional winners keep outperforming (relative momentum) but only when their own trend is positive (absolute momentum filter), reducing crash exposure (Antonacci 2014).

## Mathematical formulation
`rank_t(s) by r_t^{(L)}(s); long top-k with r>0, short bottom-k with r<0; weights vol-targeted, rebalanced every R bars. FX has no risk-free 'cash' leg here (carry ignored - see limitations).`

## Rules
- **Entry:** Enter on rebalance days for qualifying top/bottom ranked pairs.
- **Exit:** Exit when a pair leaves the top/bottom-k or fails the absolute filter at a rebalance.
- **Stop-loss:** None (vol targeting + portfolio risk engine).
- **Position sizing:** Vol targeting, equal risk across selected legs.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread. Swap/carry is NOT modelled (requires broker financing rates).
- **Data requirements:** >= 3 pairs, close prices.

Chosen parameters (optimised on in-sample only): `{'lookback': 250, 'top_k': 3, 'target_vol': 0.08, 'rebalance_every': 5}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 3.74% | -1.80% |
| CAGR | 1.06% | -1.21% |
| Volatility (ann.) | 4.92% | 5.61% |
| Sharpe | 0.24 | -0.19 |
| Sortino | 0.34 | -0.26 |
| Max drawdown | -7.93% | -5.38% |
| Profit factor | 1.20 | 0.57 |
| Win rate | 33.33% | 31.11% |
| Expectancy / trade | 37.81 | -85.55 |
| Avg win | 669.53 | 359.83 |
| Avg loss | -278.06 | -286.69 |
| Trades | 60.00 | 45.00 |
| Turnover (x equity / yr) | 13.47 | n/a |
| Transaction costs | 475.52 | 278.87 |

## Walk-forward analysis
Positive OOS folds: 50.00% - parameter stability: 50.00% - stitched OOS Sharpe 0.01, return -0.17%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'lookback': 250, 'top_k': 3, 'target_vol': 0.08, 'rebalance_every': 5}` | 0.446 | -0.959 | -2.36% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'lookback': 250, 'top_k': 3, 'target_vol': 0.08, 'rebalance_every': 5}` | -0.4 | -0.451 | -1.26% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'lookback': 60, 'top_k': 3, 'target_vol': 0.08, 'rebalance_every': 5}` | -0.412 | 1.33 | 3.47% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'lookback': 60, 'top_k': 2, 'target_vol': 0.08, 'rebalance_every': 5}` | 0.065 | 0.031 | 0.02% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.89
- Deflated Sharpe Ratio (prob. true SR > luck): 0.24
- Parameter stability (configs >= 50% of best Sharpe): 33.33%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -11.43% / -1.84% / 9.23%
- Max drawdown p5/p50/p95: -14.77% / -7.95% / -3.98%
- Probability of loss: 61.30%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 0.11 | 2.11% |
| spread_x2 | 0.08 | 1.48% |
| spread_x3 | 0.06 | 0.83% |
| slippage_plus_0.5pip | 0.09 | 1.70% |
| execution_delay_1bar | 0.04 | 0.36% |

Return by calendar year: {'2021': 0.0, '2022': 0.0637, '2023': -0.01, '2024': -0.0178, '2025': -0.0007, '2026': -0.0119}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | -0.60 | -0.42 |
| RANGING | 548 | 1.68 | 0.90 |
| TRENDING_DOWN | 112 | -2.02 | -1.36 |
| TRENDING_UP | 116 | 0.03 | 0.02 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | -1.18 | -0.41 |

## Research decision
**REJECT**

- FAIL: OOS Sharpe -0.19 < 0.5
- PASS: 45 OOS trades
- FAIL: walk-forward positive folds 0.5
- FAIL: PBO 0.8888888888888888 > 0.5 (selection likely overfit)
- FAIL: DSR 0.2425535213490873 < 0.9
- PASS: survives 2x spread (Sharpe 0.08)
- PASS: MC 5th pct drawdown -14.8%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
- Carry/swap not modelled; FX momentum returns are materially affected by carry.
