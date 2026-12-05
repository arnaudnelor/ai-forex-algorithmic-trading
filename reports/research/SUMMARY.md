# Research programme summary

Data: `yahoo_csv_rebuilt` timeframe D1, symbols AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY, 2021-01-21 -> 2026-01-16

All results are produced by `scripts/run_research.py` from the stored data. Costs use ASSUMED spreads where the source has no bid/ask (Yahoo). No strategy is approved for live trading by research alone.

## Comparison

| strategy                  | decision     |   is_sharpe |   oos_sharpe |   oos_return |   oos_max_dd |   oos_trades |   oos_win_rate |   oos_profit_factor |   wf_pos_folds |     pbo |     dsr |   sharpe_spread_x2 |   param_stability |
|:--------------------------|:-------------|------------:|-------------:|-------------:|-------------:|-------------:|---------------:|--------------------:|---------------:|--------:|--------:|-------------------:|------------------:|
| ma_crossover              | REJECT       |      -0.04  |       -0.97  |       -0.078 |       -0.084 |           17 |          0.176 |               0.143 |           0.5  |   0.937 |   0.068 |             -0.342 |             0     |
| dual_momentum             | REJECT       |       0.239 |       -0.188 |       -0.018 |       -0.054 |           45 |          0.311 |               0.567 |           0.5  |   0.889 |   0.243 |              0.083 |             0.333 |
| mean_reversion            | REJECT       |       0.634 |        0.363 |        0.009 |       -0.022 |           25 |          0.76  |               1.179 |           0.75 |   0.591 |   0.526 |              0.501 |             0.444 |
| trend_following           | REJECT       |      -0.341 |       -0.524 |       -0.037 |       -0.071 |           85 |          0.353 |               0.706 |           0.25 |   0.599 |   0.143 |             -0.436 |             0     |
| breakout                  | REJECT       |      -0.278 |       -1.312 |       -0.15  |       -0.188 |           91 |          0.253 |               0.552 |           0    |   0.548 |   0.02  |             -0.676 |             0     |
| volatility_breakout       | INCONCLUSIVE |       1.324 |        0.577 |        0.094 |       -0.082 |         1306 |          0.515 |               1.059 |           0.75 |   0     |   0     |              0.258 |             0.333 |
| stat_arb                  | INCONCLUSIVE |       0.882 |        1.293 |        0.039 |       -0.018 |           58 |          0.672 |               1.757 |           0.75 |   0.401 |   0.756 |              0.984 |             0.667 |
| pairs_trading             | REJECT       |       0.269 |       -0.45  |       -0     |       -0.001 |            2 |          0.5   |               0.543 |           0    |   0.79  |   0.126 |              0.249 |             0.167 |
| momentum                  | REJECT       |       0.418 |       -0.414 |       -0.033 |       -0.05  |           95 |          0.379 |               0.537 |           0    |   0.615 |   0.12  |              0.115 |             0.125 |
| vwap_reversion            | REJECT       |       0.513 |        0.587 |        0.019 |       -0.022 |           86 |          0.605 |               1.482 |           0.5  |   0.937 |   0.664 |              0.477 |             0.444 |
| scalp_london_breakout     | NOT_RUN      |     nan     |      nan     |      nan     |      nan     |          nan |        nan     |             nan     |         nan    | nan     | nan     |            nan     |           nan     |
| scalp_bollinger_reversion | NOT_RUN      |     nan     |      nan     |      nan     |      nan     |          nan |        nan     |             nan     |         nan    | nan     | nan     |            nan     |           nan     |
| scalp_momentum_burst      | NOT_RUN      |     nan     |      nan     |      nan     |      nan     |          nan |        nan     |             nan     |         nan    | nan     | nan     |            nan     |           nan     |

## Ranking (strategy ranking engine)

|   rank | strategy            | decision     |   score |   oos_sharpe |   oos_sortino |   oos_max_dd |   wf_sharpe |   stability |   pbo |   dsr |   cost_sensitivity_sharpe_drop_2x | best_regime   | worst_regime   |
|-------:|:--------------------|:-------------|--------:|-------------:|--------------:|-------------:|------------:|------------:|------:|------:|----------------------------------:|:--------------|:---------------|
|      1 | stat_arb            | INCONCLUSIVE |   1.382 |        1.293 |         1.974 |       -0.018 |       1.112 |       0.778 | 0.401 | 0.756 |                             0.054 | RANGING       | TRENDING_UP    |
|      2 | volatility_breakout | INCONCLUSIVE |   0.274 |        0.577 |         0.91  |       -0.082 |       0.649 |       0.722 | 0     | 0     |                             0.828 | RANGING       | TRENDING_DOWN  |
|      3 | mean_reversion      | REJECT       |   0.137 |        0.363 |         0.495 |       -0.022 |       0.249 |       0.731 | 0.591 | 0.526 |                             0.027 | QUIET         | TRENDING_DOWN  |
|      4 | vwap_reversion      | REJECT       |  -0     |        0.587 |         0.917 |       -0.022 |      -0.622 |       0.593 | 0.937 | 0.664 |                             0.059 | QUIET         | TRENDING_DOWN  |
|      5 | dual_momentum       | REJECT       |  -1.052 |       -0.188 |        -0.264 |       -0.054 |       0.013 |       0.333 | 0.889 | 0.243 |                             0.025 | RANGING       | TRENDING_DOWN  |
|      6 | momentum            | REJECT       |  -1.064 |       -0.414 |        -0.573 |       -0.05  |      -0.905 |       0.347 | 0.615 | 0.12  |                             0.038 | RANGING       | TRENDING_UP    |
|      7 | trend_following     | REJECT       |  -1.126 |       -0.524 |        -0.722 |       -0.071 |      -0.612 |       0.389 | 0.599 | 0.143 |                             0.038 | TRENDING_DOWN | QUIET          |
|      8 | pairs_trading       | REJECT       |  -1.31  |       -0.45  |        -0.497 |       -0.001 |      -0.261 |       0.25  | 0.79  | 0.126 |                             0.017 | RANGING       | QUIET          |
|      9 | ma_crossover        | REJECT       |  -1.949 |       -0.97  |        -1.291 |       -0.084 |       0.232 |       0.361 | 0.937 | 0.068 |                             0.015 | RANGING       | QUIET          |
|     10 | breakout            | REJECT       |  -2.001 |       -1.312 |        -1.82  |       -0.188 |      -1.161 |       0.278 | 0.548 | 0.02  |                             0.079 | TRENDING_DOWN | RANGING        |

## Cointegration tests

- AUDUSD/NZDUSD: Engle-Granger p=0.270, hedge ratio 0.796, half-life 58.3 bars
- EURUSD/GBPUSD: Engle-Granger p=0.015, hedge ratio 0.931, half-life 34.1 bars
- EURUSD/USDCHF: Engle-Granger p=0.448, hedge ratio -0.462, half-life 154.6 bars

## Machine-learning evaluation (purged walk-forward, net of costs)

> Multiple-testing caution: ~8 models x 3 pairs are evaluated, so a few RETAIN verdicts are expected by chance alone.
> Treat RETAIN as a hypothesis for a fresh hold-out / paper test, not as a validated edge. Before the snapshot-close
> rebuild (see DEVELOPMENT_LOG), these models showed Sharpe ~2 purely from look-ahead in the vendor's high/low.

### EURUSD
| model | OOS Sharpe (net) | hit rate | verdict |
|---|---|---|---|
| baseline_momentum_rule | 0.465 | 0.492 | BASELINE |
| baseline_long | 0.455 | 0.482 | BASELINE |
| gradient_boosting | 0.427 | 0.518 | REJECT |
| xgboost | 0.395 | 0.515 | REJECT |
| svm_rbf | 0.364 | 0.523 | REJECT |
| lightgbm | 0.205 | 0.514 | REJECT |
| linear_regression | -0.066 | 0.5 | REJECT |
| logistic_ridge | -0.303 | 0.512 | REJECT |
| random_forest | -0.331 | 0.511 | REJECT |

- EURUSD_qlearning: Q-learning OOS Sharpe 0.00 -> REJECT
### USDJPY
| model | OOS Sharpe (net) | hit rate | verdict |
|---|---|---|---|
| linear_regression | 1.345 | 0.543 | RETAIN |
| gradient_boosting | 1.025 | 0.53 | RETAIN |
| lightgbm | 0.942 | 0.527 | RETAIN |
| svm_rbf | 0.696 | 0.542 | REJECT |
| xgboost | 0.66 | 0.524 | REJECT |
| baseline_long | 0.599 | 0.541 | BASELINE |
| random_forest | 0.53 | 0.527 | REJECT |
| logistic_ridge | 0.492 | 0.53 | REJECT |
| baseline_momentum_rule | -0.052 | 0.529 | BASELINE |

- USDJPY_qlearning: Q-learning OOS Sharpe -0.54 -> REJECT
### GBPUSD
| model | OOS Sharpe (net) | hit rate | verdict |
|---|---|---|---|
| baseline_long | 0.507 | 0.516 | BASELINE |
| baseline_momentum_rule | 0.257 | 0.495 | BASELINE |
| svm_rbf | -0.363 | 0.484 | REJECT |
| logistic_ridge | -0.492 | 0.48 | REJECT |
| linear_regression | -0.645 | 0.466 | REJECT |
| random_forest | -0.864 | 0.473 | REJECT |
| xgboost | -1.004 | 0.463 | REJECT |
| gradient_boosting | -1.171 | 0.457 | REJECT |
| lightgbm | -1.202 | 0.458 | REJECT |

- GBPUSD_qlearning: Q-learning OOS Sharpe 0.80 -> RETAIN

LSTM: {'status': 'NOT_RUN', 'reason': 'PyTorch not installed (pip install torch). Implementation present but untested here.'}
