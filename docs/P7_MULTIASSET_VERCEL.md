# P7 — Multi-asset Market Intelligence Terminal (Vercel)

## Architecture
```
GitHub Actions (market-scan.yml, every 2h weekdays + daily weekend)
   └─ qmulti scan  → data/market/{latest,status,rank_history}.json
                     data/market/snapshots/YYYY-MM-DD.json  (never overwritten)
                     data/market/bars/D1/<id>.json
   └─ git commit → public repo
Vercel (Hobby)
   ├─ static React terminal (12 dashboards)           platforms/p6_terminal/frontend/dist
   ├─ /api/data   whitelisted proxy → raw.githubusercontent (DATA_BASE_URL), fallback /data bundle
   ├─ /api/chart  Yahoo chart (1m…1y) live fetch, fallback stored daily bars
   ├─ /api/health
   └─ middleware.ts  Basic auth when DASHBOARD_PASSWORD is set; 120 req/min/IP on API
```
Vercel functions never run continuously; the "worker" is the scheduled GitHub Action.
A data-only commit does not trigger a Vercel rebuild (`ignoreCommand`): /api/data reads the new files directly from GitHub.

## Deploy (steps that need the account owner)
1. Push this folder to `github.com/arnaudnelor/ai-forex-algorithmic-trading` (branch `main`).
2. vercel.com/new → Import that repo → Framework preset **Other** (build/install/output come from `vercel.json`) → Deploy.
3. Optional env vars (Vercel → Settings → Environment Variables):
   | Name | Purpose | Default |
   |---|---|---|
   | `DASHBOARD_PASSWORD` | turns on Basic auth for the whole site | unset = public |
   | `DASHBOARD_USER` | Basic-auth user | `trader` |
   | `DATA_BASE_URL` | where snapshots are read | raw GitHub URL of this repo `/main/data/market` |
4. GitHub → Actions → enable workflows → run **market-scan** once manually (`Run workflow`). It then runs on schedule.
5. Repo Settings → Actions → General → Workflow permissions: **Read and write** (needed to commit data).

No secrets or broker keys are needed. Real trading stays disabled; the terminal is analysis + simulation only.

## Data provider evaluation (verified Dec 2026 where cited in the hand-off)
| Provider | Classes | Intraday | Real-time | Free limit | Licence | Use here |
|---|---|---|---|---|---|---|
| Yahoo chart v8 (unofficial) | FX, stocks (US/TSX/EU), indices, continuous futures, crypto | 1m (7d), 5–30m (60d), 1h (730d) | No — delayed, unofficial | undocumented, 429s under load | personal use only, may break | primary (labelled delayed/unofficial) |
| Stooq CSV | stocks, indices, FX, some futures | no | no | lenient | free EOD | daily fallback |
| Binance public klines | crypto | yes | near real-time for crypto | generous weight limits | public market data | crypto |
| Frankfurter (ECB) | ~30 FX | no | no (daily fix, close only) | free | ECB reference rates | FX fallback (close-only flagged) |
| Twelve Data Basic | US stocks, FX, crypto | yes | yes for US/FX/crypto | 8 credits/min, 800/day | key required | **not wired** — would need a free key (GitHub secret) |
| Alpha Vantage free | stocks, FX, crypto | limited | no | 25 req/day | key required | too small for 107 instruments |
| Paid (Polygon/Massive, EODHD, Databento, broker feeds) | all | yes | yes | paid | commercial | not used — needs your authorisation to spend |

## Limitations (honest)
- Live provider endpoints could not be reached from the build sandbox: parsers are tested on schema fixtures, failover on mock transports. First real run = first GitHub Action run.
- The committed `data/market` was produced offline from your own FX files (7 instruments, marked stale). The first Action run replaces it with the full 107-instrument scan.
- Yahoo data is delayed and unofficial; everything is labelled "Delayed / unofficial — not real-time".
- Continuous futures are unadjusted front-month; roll-day returns are excluded from metrics; exchange holiday calendars are approximated.
- Scenarios are hypothetical, rule statistics are backtested; nothing is a forecast or a promise.

<!-- deploy trigger 2026-12-06T03:49:36Z -->
