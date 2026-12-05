// GET /api/chart?id=EURUSD&tf=1h[&from=unix&to=unix]
// Primary: Yahoo Finance chart API (unofficial, delayed). Fallback for >= 1d: stored daily bars
// written by the scheduled scan. Every response states provider, delay status and timestamps.
import { aggregate, clip, fourHourKey, fromStored, parseYahoo, TIMEFRAMES, yearKey, type Bar } from "./_lib/bars.js";
import { BY_ID, DATA_BASE_URL, err, fetchWithTimeout, json, rateLimited } from "./_lib/core.js";

const CACHE: Record<string, number> = { "1m": 30, "5m": 60, "15m": 120, "30m": 120, "1h": 300, "4h": 300, "1d": 900, "1w": 3600, "1mo": 3600, "1y": 3600 };

async function yahoo(symbol: string, tf: string, from?: number, to?: number) {
  const spec = TIMEFRAMES[tf];
  const qs = from != null && spec.maxDays > 3650
    ? `period1=${from}&period2=${to ?? Math.floor(Date.now() / 1000)}&interval=${spec.interval}`
    : `range=${spec.range}&interval=${spec.interval}`;
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?${qs}&includePrePost=false`;
  const r = await fetchWithTimeout(url, 8000);
  if (!r.ok) throw new Error(`yahoo HTTP ${r.status}`);
  const { bars, meta } = parseYahoo(await r.json());
  let out: Bar[] = bars;
  if (spec.aggregate === "4h") out = aggregate(bars, fourHourKey);
  if (spec.aggregate === "year") out = aggregate(bars, yearKey);
  const delay = meta.exchangeDataDelayedBy as number | undefined;
  return { bars: out, provider: "yahoo", delay: delay === 0 ? "near real-time (unofficial)" : delay ? `delayed ~${delay} min` : "delayed (unofficial)", meta };
}

async function stored(id: string, tf: string) {
  const r = await fetchWithTimeout(`${DATA_BASE_URL}/bars/D1/${id}.json`, 6000);
  if (!r.ok) throw new Error(`stored bars HTTP ${r.status}`);
  const d = await r.json();
  return { bars: fromStored(d.bars, tf), provider: `stored daily bars (${d.provider}, fetched ${d.fetched_at})`, delay: "end of day (cached)", meta: {} };
}

export default {
  async fetch(request: Request): Promise<Response> {
    if (rateLimited(request)) return err(429, "rate limit exceeded");
    const u = new URL(request.url);
    const id = (u.searchParams.get("id") ?? "").toUpperCase();
    const tf = u.searchParams.get("tf") ?? "1d";
    const inst = BY_ID.get(id);
    if (!inst) return err(400, "unknown instrument id");
    if (!TIMEFRAMES[tf]) return err(400, `tf must be one of ${Object.keys(TIMEFRAMES).join(", ")}`);
    const num = (k: string) => {
      const v = u.searchParams.get(k);
      if (v == null || v === "") return undefined;
      const n = Number(v);
      return Number.isFinite(n) && n > 0 && n < 4e9 ? Math.floor(n) : NaN;
    };
    const from = num("from"), to = num("to");
    if (Number.isNaN(from) || Number.isNaN(to)) return err(400, "from/to must be unix seconds");
    const errors: string[] = [];
    for (const src of [() => yahoo(inst.yahoo, tf, from, to), () => (["1d", "1w", "1mo", "1y"].includes(tf) ? stored(inst.id, tf) : Promise.reject(new Error("no intraday fallback")))]) {
      try {
        const res = await src();
        const bars = clip(res.bars, from, to);
        return json({ id, name: inst.name, tf, provider: res.provider, delay: res.delay, fetched_at: new Date().toISOString(),
                      last_bar: bars.length ? new Date(bars[bars.length - 1].time * 1000).toISOString() : null,
                      fallback: res.provider !== "yahoo", errors, currency: (res.meta as any).currency ?? inst.currency ?? null, bars },
                    200, CACHE[tf]);
      } catch (e) {
        errors.push(String((e as Error).message ?? e).slice(0, 160));
      }
    }
    return json({ id, tf, error: "all data sources failed", errors, bars: [] }, 502);
  },
};
