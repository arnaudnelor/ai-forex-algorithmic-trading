# End-to-end acceptance run

Run at 2026-12-05T21:32:24.696942+00:00 - database `postgresql` - 140s - data: user Yahoo daily files (rebuilt snapshot bars), mode SIMULATION

| Criterion | Result | Evidence |
|---|---|---|
| 1. Market data collected | PASS | 7 pairs ingested & validated (scores [0.95]); real-time engine processed 240 quotes -> 60 bars |
| 2. Data stored and retrieved | PASS | 9079 bars in postgresql; EURUSD round-trip identical (1297 bars) |
| 3. Strategies backtested | PASS | stat_arb -> INCONCLUSIVE (OOS Sharpe 1.29); ma_crossover -> REJECT (OOS Sharpe -0.97); 2 runs persisted |
| 4. Trading signals generated | PASS | 2730 signals over 390 bars (97 STRONG/MODERATE); engines validated in-sample: 2/35 |
| 5. Signals evaluated by risk controls | PASS | 17 signed risk decisions; probe order without stop / oversize rejected: ['stop_loss_present', 'position_notional', 'gross_exposure', 'currency_exposure'] |
| 6. Orders executed in simulation | PASS | 17 orders, 33 fills, 16 closed trades (mode SIMULATION, bar fills at next open) |
| 7. Positions monitored | PASS | 390 equity snapshots; 1 open position(s) at end; reconciliation ok=True |
| 8. Performance calculated | PASS | final equity 101,443.91; total return 1.44%; Sharpe 0.42; max DD -2.24%; trades 16 |
| 9. Reports generated | PASS | 24 files (daily_risk, daily_trading, monthly_performance, simulation_period, strategy_validation, weekly_strategy) in JSON/MD/XLSX/PDF |
| 10. All modules communicate | PASS | API {'market': 200, 'signals': 200, 'execution': 200, 'performance': 200, 'risk': 200, 'lab': 200, 'system': 200}; bus messages 3047; audit chain verified (2840 records); one decision reconstructed: ['signal_generated', 'risk_decision', 'order_request', 'order_status', 'fill', 'fill', 'trade_closed'] |

**Overall: PASS**

Simulation results on daily data are a plumbing demonstration, not evidence of a tradable edge.

```json
{
  "start": "2024-07-15 00:00:00+00:00",
  "end": "2026-01-16 00:00:00+00:00",
  "bars": 390,
  "signals": 2730,
  "actionable_signals": 97,
  "orders": 17,
  "fills": 33,
  "trades": 16,
  "final_equity": 101443.91367372738,
  "risk_state": "NORMAL",
  "audit_ok": true,
  "audit_records": 2839
}
```
