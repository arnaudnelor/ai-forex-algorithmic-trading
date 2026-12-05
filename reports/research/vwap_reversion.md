# Strategy research report - Rolling VWAP reversion (`vwap_reversion`)

**Decision: REJECT**  
Run `bt_7779a0e1f4cb4cd8` - 2026-12-05T21:37:18.295550+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
Price tends to revert toward the volume-weighted average price where most liquidity transacted.

## Mathematical formulation
`VWAP_t = sum(TP*V)/sum(V) over window (TP=(H+L+C)/3); d_t = (C_t - VWAP_t)/ATR-like sd; trade -sign(d) beyond entry_dev.`

## Rules
- **Entry:** |d| > entry_dev, fade the deviation.
- **Exit:** |d| < exit_dev.
- **Stop-loss:** None in template (portfolio risk engine).
- **Position sizing:** Vol targeting, 1/N.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** Volume. Spot FX has NO consolidated volume: uses tick volume when available (Dukascopy/broker); if volume is missing (Yahoo D1) the strategy falls back to TWAP and the report flags it.

Chosen parameters (optimised on in-sample only): `{'window': 10, 'entry_dev': 2.0, 'exit_dev': 0.25, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 4.12% | 1.88% |
| CAGR | 1.16% | 1.25% |
| Volatility (ann.) | 2.31% | 2.16% |
| Sharpe | 0.51 | 0.59 |
| Sortino | 0.76 | 0.92 |
| Max drawdown | -2.57% | -2.17% |
| Profit factor | 1.38 | 1.48 |
| Win rate | 66.17% | 60.47% |
| Expectancy / trade | 22.65 | 28.11 |
| Avg win | 123.65 | 142.96 |
| Avg loss | -174.90 | -147.54 |
| Trades | 201.00 | 86.00 |
| Turnover (x equity / yr) | 17.82 | n/a |
| Transaction costs | 584.20 | 267.92 |

## Walk-forward analysis
Positive OOS folds: 50.00% - parameter stability: 50.00% - stitched OOS Sharpe -0.62, return -3.00%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'window': 10, 'entry_dev': 2.0, 'exit_dev': 0.25, 'target_vol': 0.08}` | 0.403 | -2.332 | -2.21% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'window': 50, 'entry_dev': 2.0, 'exit_dev': 0.25, 'target_vol': 0.08}` | 0.569 | -1.37 | -2.56% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'window': 20, 'entry_dev': 2.0, 'exit_dev': 0.25, 'target_vol': 0.08}` | 0.545 | 1.218 | 1.18% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'window': 20, 'entry_dev': 2.0, 'exit_dev': 0.25, 'target_vol': 0.08}` | 0.664 | 0.95 | 0.59% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.94
- Deflated Sharpe Ratio (prob. true SR > luck): 0.66
- Parameter stability (configs >= 50% of best Sharpe): 44.44%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -1.71% / 2.18% / 5.86%
- Max drawdown p5/p50/p95: -3.80% / -1.99% / -1.12%
- Probability of loss: 18.70%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 0.54 | 6.10% |
| spread_x2 | 0.48 | 5.40% |
| spread_x3 | 0.42 | 4.70% |
| slippage_plus_0.5pip | 0.50 | 5.62% |
| execution_delay_1bar | 0.52 | 5.95% |

Return by calendar year: {'2021': 0.0202, '2022': 0.001, '2023': 0.006, '2024': -0.0041, '2025': 0.0358, '2026': 0.0011}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | 0.81 | 1.18 |
| RANGING | 548 | 0.66 | 0.92 |
| TRENDING_DOWN | 112 | -1.95 | -1.64 |
| TRENDING_UP | 116 | -0.04 | -0.05 |
| UNKNOWN | 34 | 0.66 | 0.67 |
| VOLATILE | 226 | 1.03 | 0.86 |

## Research decision
**REJECT**

- PASS: OOS Sharpe 0.59 >= 0.5
- PASS: 86 OOS trades
- FAIL: walk-forward positive folds 0.5
- FAIL: PBO 0.9365079365079365 > 0.5 (selection likely overfit)
- FAIL: DSR 0.6636668597992799 < 0.9
- PASS: survives 2x spread (Sharpe 0.48)
- PASS: MC 5th pct drawdown -3.8%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
- Spot FX has no consolidated volume; without tick volume this runs as a TWAP proxy.
