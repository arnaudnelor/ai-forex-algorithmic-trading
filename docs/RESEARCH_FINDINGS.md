# Research findings (from the code, on your data)

Data: Yahoo daily OHLC for AUDUSD, EURUSD, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY, 2021-01-21 → 2026-01-19
(1,298 bars each). No bid/ask, no volume. Costs use assumed spreads (EURUSD 1.0, GBPUSD 1.4, USDJPY 1.2, AUDUSD 1.3,
USDCAD 1.7, NZDUSD 1.9, USDCHF 1.7 pips) + 0.2 pip slippage per fill.

## 1. Data-quality findings (P1)

| Finding | Evidence | Treatment |
|---|---|---|
| High/low not containing open/close | 29–69 bars per pair | envelope repaired, counted in quality report |
| Bad prints | AUDUSD 2022-10-10 open 0.7362 vs ≈0.64 market; 1 USDJPY print | spike repair (open → previous close, wick clipped) |
| **Snapshot close** | median abs(close−open)/range ≈ 0.000 for all pairs; open == close on 55–74% of days (GBPUSD 7%); next-day open moves ≈ 50% of range | bars rebuilt: open = snapshot(t), close = snapshot(t+1); H/L widened |

**Why it matters:** with raw bars, the ML models scored OOS Sharpe up to 2.7 *after costs* (most above 1.0) — impossible on daily
FX. Removing H/L features or rebuilding the bars removed the "edge" (EURUSD XGBoost 1.99 → 0.40). The platform
now (a) detects the artifact during validation, (b) rebuilds automatically during ingestion, (c) flags any OOS
Sharpe above 2.5 (strategies) / 1.5 (ML) as SUSPICIOUS instead of reporting it.

## 2. Strategy validation (P2) — `reports/research/SUMMARY.md` has the full tables

| Strategy | Decision | OOS Sharpe | Key reason |
|---|---|---|---|
| stat_arb | INCONCLUSIVE | 1.29 | passes OOS, walk-forward (75%), PBO 0.40, 2× spread (0.98); fails DSR (0.76 < 0.90). Small return: CAGR 2.6% at 2.0% vol |
| volatility_breakout | INCONCLUSIVE | 0.58 | IS 1.32 → OOS 0.58; DSR 0.00; cost-fragile (0.26 at 2× spread); relies on H/L (approximate on rebuilt bars) |
| mean_reversion, vwap_reversion | REJECT | 0.36 / 0.59 | too few trades and/or high PBO |
| ma_crossover, trend_following, momentum, dual_momentum, breakout, pairs_trading | REJECT | negative | no out-of-sample edge after costs on 2021–2026 daily data |
| 3 scalping strategies | NOT_RUN | — | need intraday bid/ask data |

Cointegration (full sample): EURUSD/GBPUSD p = 0.015 (hedge 0.93, half-life ≈ 34 days); AUDUSD/NZDUSD p = 0.27
(not cointegrated in this period — the default pairs leg is therefore unlikely to work; this is a full-sample
test and must not be used to pick the pair without walk-forward re-testing).

ML after the fix: most models ≤ baselines on EURUSD/GBPUSD; three USDJPY models "RETAIN" but with ≈ 24 model×pair
tests a few passes are expected by chance — treat them as hypotheses for a fresh hold-out.

## 3. Signal engines (P3)

In-sample calibration validated only `eng_trend_pullback` and `eng_momentum` on USDJPY (positive expectancy with
lower 95% CI > 0, n ≥ 30). Engines are unstable across periods (e.g. EURUSD trend-pullback −0.16R in-sample, +0.35R
out-of-sample). Combining ≥ 2 agreeing engines did **not** improve results (consensus −0.30R IS / −0.58R OOS on EURUSD).

## 4. What to do next
1. Get intraday bid/ask data (Dukascopy, free) for the 7 core pairs → rerun everything; this is the prerequisite for scalping.
2. Paper-trade nothing until a strategy reaches CANDIDATE_FOR_PAPER_TRADING on bid/ask data.
3. For stat_arb: extend history (more regimes), add carry, test at the higher spreads of your actual broker.
