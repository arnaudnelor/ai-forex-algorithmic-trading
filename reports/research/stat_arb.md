# Strategy research report - Residual (factor-neutral) statistical arbitrage (`stat_arb`)

**Decision: INCONCLUSIVE**  
Run `bt_b88493151484481f` - 2026-12-05T21:37:11.032118+00:00 - data `yahoo_csv_rebuilt` hash `878f0ecdb8fda03cd1444b8b6099e9d6` - timeframe D1  
Symbols: AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY  
Period: 2021-01-21 00:00:00+00:00 -> split 2024-07-15 00:00:00+00:00 -> 2026-01-16 00:00:00+00:00

> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not
> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.

## Hypothesis
After removing the common USD factor, idiosyncratic currency-pair moves mean-revert (Avellaneda & Lee 2010 adapted to FX).

## Mathematical formulation
`Orient every pair as XXX/USD return r_s; F_t = mean_s r_s (USD factor); rolling beta_s; e_s,t = r_s,t - beta_s F_t; X_s = cumulative sum of e over resid_window; z = standardised X; trade -sign(z).`

## Rules
- **Entry:** |z| > entry_z (fade the idiosyncratic move), legs sized to be factor-neutral on average.
- **Exit:** |z| < exit_z.
- **Stop-loss:** None in template.
- **Position sizing:** Vol targeting per leg, 1/N; residual weights re-oriented to the traded pair direction.
- **Transaction costs:** Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.
- **Data requirements:** >= 4 USD pairs; close prices.

Chosen parameters (optimised on in-sample only): `{'beta_window': 120, 'resid_window': 20, 'entry_z': 1.5, 'exit_z': 0.3, 'target_vol': 0.08}`

## Results

| Metric | In-sample | Out-of-sample |
|---|---|---|
| Total return | 4.32% | 3.88% |
| CAGR | 1.22% | 2.57% |
| Volatility (ann.) | 1.39% | 1.98% |
| Sharpe | 0.88 | 1.29 |
| Sortino | 1.28 | 1.97 |
| Max drawdown | -1.61% | -1.83% |
| Profit factor | 1.54 | 1.76 |
| Win rate | 61.86% | 67.24% |
| Expectancy / trade | 47.85 | 66.28 |
| Avg win | 219.46 | 228.76 |
| Avg loss | -230.44 | -267.23 |
| Trades | 97.00 | 58.00 |
| Turnover (x equity / yr) | 9.31 | n/a |
| Transaction costs | 310.75 | 205.17 |

## Walk-forward analysis
Positive OOS folds: 75.00% - parameter stability: 100.00% - stitched OOS Sharpe 1.11, return 2.61%

| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |
|---|---|---|---|---|---|
| 0 | 2024-06-10 -> 2024-10-30 | `{'beta_window': 120, 'resid_window': 20, 'entry_z': 2.0, 'exit_z': 0.3, 'target_vol': 0.08}` | 0.931 | 1.046 | 0.94% |
| 1 | 2024-10-31 -> 2025-03-25 | `{'beta_window': 120, 'resid_window': 20, 'entry_z': 2.0, 'exit_z': 0.3, 'target_vol': 0.08}` | 1.24 | 2.452 | 1.08% |
| 2 | 2025-03-26 -> 2025-08-19 | `{'beta_window': 120, 'resid_window': 20, 'entry_z': 2.0, 'exit_z': 0.3, 'target_vol': 0.08}` | 1.402 | 1.117 | 0.61% |
| 3 | 2025-08-20 -> 2026-01-13 | `{'beta_window': 120, 'resid_window': 20, 'entry_z': 2.0, 'exit_z': 0.3, 'target_vol': 0.08}` | 1.358 | -0.131 | -0.04% |

## Overfitting diagnostics
- Configurations tried: 9
- Probability of Backtest Overfitting (CSCV): 0.40
- Deflated Sharpe Ratio (prob. true SR > luck): 0.76
- Parameter stability (configs >= 50% of best Sharpe): 66.67%

## Monte Carlo (block bootstrap of OOS returns)
- Final return p5/p50/p95: -0.13% / 3.70% / 7.65%
- Max drawdown p5/p50/p95: -3.39% / -1.83% / -0.86%
- Probability of loss: 5.70%

## Robustness
| Scenario | Sharpe | Total return |
|---|---|---|
| base | 1.04 | 8.50% |
| spread_x2 | 0.98 | 8.03% |
| spread_x3 | 0.93 | 7.59% |
| slippage_plus_0.5pip | 1.00 | 8.18% |
| execution_delay_1bar | 0.91 | 7.30% |

Return by calendar year: {'2021': 0.0, '2022': 0.0123, '2023': 0.0211, '2024': 0.0257, '2025': 0.0242, '2026': -0.0008}

## Performance by market regime
| Regime | Bars | Mean bar return (bp) | Sharpe |
|---|---|---|---|
| QUIET | 261 | 0.10 | 0.18 |
| RANGING | 548 | 1.40 | 2.47 |
| TRENDING_DOWN | 112 | 0.78 | 1.28 |
| TRENDING_UP | 116 | -1.75 | -2.93 |
| UNKNOWN | 34 | 0.00 | 0.00 |
| VOLATILE | 226 | 0.64 | 0.84 |

## Research decision
**INCONCLUSIVE**

- PASS: OOS Sharpe 1.29 >= 0.5
- PASS: 58 OOS trades
- PASS: 75% positive WF folds
- PASS: PBO 0.4007936507936508
- FAIL: DSR 0.7558369145588254 < 0.9
- PASS: survives 2x spread (Sharpe 0.98)
- PASS: MC 5th pct drawdown -3.4%
- CAVEAT: costs use ASSUMED spreads (no bid/ask in data)

## Limitations
- Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.
