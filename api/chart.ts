// GET /api/chart?id=EURUSD&tf=1h[&from=unix&to=unix]
// Primary: Yahoo Finance chart API (unofficial, delayed). Fallback for >= 1d: stored daily bars
// written by the scheduled scan. Every response states provider, delay status and timestamps.
import { aggregate, clip, fourHourKey, fromStored, monthKey, parseYahoo, TIMEFRAMES, weekKey, yearKey, type Bar } from "./_lib/bars.js";
import { BY_ID, DATA_BASE_URL, err, fetchWithTimeout, json, rateLimited } from "./_lib/core.js";

const CACHE: Record<string, number> = { "1m": 30, "5m": 60, "15m": 120, "30m": 120, "1h": 300, "4h": 300, "1d": 900, "1w": 3600, "1mo": 3600, "1y": 3600 };

async function yahoo(symbol: string, tf: string, from?: number, to?: number) {
  const spec = TIMEFRAMES[tf];
  const now = Math.floor(Date.now() / 1000);
  const limitFrom = now - spec.maxDays * 86400; // provider history limit for this timeframe
  // Daily and longer: explicit period1/period2. With range=max (or 10y) Yahoo silently downsamples
  // "1d" to monthly bars for long histories - verified live on 2026-12-06.
  const daily = !/m$/.test(spec.interval) || spec.interval === "1mo";
  let qs: string;
  let note: string | null = null;
  if (daily) qs = `period1=${from ?? Math.max(0, limitFrom)}&period2=${to ?? now}&interval=${spec.interval}`;
  else if (from != null || to != null) {
    // intraday history is limited by the provider: clamp to what exists and SAY so
    const p1 = Math.max(from ?? limitFrom, limitFrom + 60);
    const p2 = Math.min(to ?? now, now);
    if (p2 <= p1) throw new Error(`requested period is older than the provider's ${tf} history (last ${spec.maxDays} days)`);
    if (from != null && from < limitFrom) note = `${tf} history is limited to the last ${spec.maxDays} days by the provider; earlier part of the period has no ${tf} data`;
    qs = `period1=${p1}&period2=${p2}&interval=${spec.interval}`;
  } else qs = `range=${spec.range}&interval=${spec.interval}`;
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?${qs}&includePrePost=false`;
  const r = await fetchWithTimeout(url, 8000);
  if (!r.ok) throw new Error(`yahoo HTTP ${r.status}`);
  const { bars, meta } = parseYahoo(await r.json());
  if (daily && bars.length < 3 && (from == null || (to ?? now) - from > 30 * 86400)) throw new Error(`yahoo returned only ${bars.length} ${spec.interval} bar(s)`);
  // refuse silently-downsampled answers so the stored-bars fallback is used instead
  const expected: Record<string, number> = { "1d": 86400 * 4, "1wk": 86400 * 10 };
  if (expected[spec.interval] && bars.length > 10) {
    const gaps = bars.slice(-30).map((b, i, a) => (i ? b.time - a[i - 1].time : 0)).slice(1).sort((x, y) => x - y);
    if (gaps[Math.floor(gaps.length / 2)] > expected[spec.interval]) throw new Error(`yahoo returned coarser bars than ${spec.interval}`);
  }
  let out: Bar[] = bars;
  if (spec.aggregate === "4h") out = aggregate(bars, fourHourKey);
  if (spec.aggregate === "year") out = aggregate(bars, yearKey);
  const delay = meta.exchangeDataDelayedBy as number | undefined;
  return { bars: out, provider: "yahoo", delay: delay ? `delayed ~${delay} min (unofficial)` : "delayed (unofficial, delay not stated)", meta, note,
           first_available: typeof meta.firstTradeDate === "number" ? new Date((meta.firstTradeDate as number) * 1000).toISOString() : null,
           history_limit_days: spec.maxDays >= 36500 ? null : spec.maxDays };
}

// 24-hour markets only: daily+ bars BUILT from Yahoo's real hourly bars (UTC days) when Yahoo has
// no usable daily series for the symbol (e.g. CNH=X). Labelled as aggregated.
async function yahooFromHourly(symbol: string, tf: string) {
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?range=730d&interval=60m`;
  const r = await fetchWithTimeout(url, 8000);
  if (!r.ok) throw new Error(`yahoo hourly HTTP ${r.status}`);
  const { bars, meta } = parseYahoo(await r.json());
  const day = aggregate(bars, (t) => Math.floor(t / 86400) * 86400);
  const out = tf === "1d" ? day : tf === "1w" ? aggregate(day, weekKey) : tf === "1mo" ? aggregate(day, monthKey) : aggregate(day, yearKey);
  return { bars: out, provider: "yahoo (daily bars aggregated from hourly, UTC days)", delay: "delayed (unofficial, delay not stated)", meta, note: "Yahoo publishes no usable daily series for this symbol: daily bars are aggregated from its hourly bars over the last 730 days",
           first_available: day.length ? new Date(day[0].time * 1000).toISOString() : null, history_limit_days: 730 };
}

async function stored(id: string, tf: string) {
  const r = await fetchWithTimeout(`${DATA_BASE_URL}/bars/D1/${id}.json`, 6000);
  if (!r.ok) throw new Error(`stored bars HTTP ${r.status}`);
  const d = await r.json();
  const b = fromStored(d.bars, tf);
  return { bars: b, provider: `stored daily bars (${d.provider}, fetched ${d.fetched_at})`, delay: "end of day (cached)", meta: {}, note: "stored copy holds only the most recent ~3 years",
           first_available: b.length ? new Date(b[0].time * 1000).toISOString() : null, history_limit_days: null };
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
    const daily = ["1d", "1w", "1mo", "1y"].includes(tf);
    const h24 = inst.asset_class === "forex" || inst.asset_class === "crypto";
    for (const src of [() => yahoo(inst.yahoo, tf, from, to),
                       () => (daily && h24 ? yahooFromHourly(inst.yahoo, tf) : Promise.reject(new Error("hourly aggregation only for 24h markets"))),
                       () => (daily ? stored(inst.id, tf) : Promise.reject(new Error("no intraday fallback")))]) {
      try {
        const res = await src();
        const bars = clip(res.bars, from, to);
        return json({ id, name: inst.name, tf, provider: res.provider, delay: res.delay, fetched_at: new Date().toISOString(),
                      last_bar: bars.length ? new Date(bars[bars.length - 1].time * 1000).toISOString() : null,
                      first_bar: bars.length ? new Date(bars[0].time * 1000).toISOString() : null,
                      first_available: res.first_available, history_limit_days: res.history_limit_days, note: res.note ?? null,
                      requested: { from: from ?? null, to: to ?? null }, exchange_tz: (res.meta as any).exchangeTimezoneName ?? null,
                      fallback: res.provider !== "yahoo", errors, currency: (res.meta as any).currency ?? inst.currency ?? null, bars },
                    200, CACHE[tf]);
      } catch (e) {
        errors.push(String((e as Error).message ?? e).slice(0, 160));
      }
    }
    return json({ id, tf, error: "all data sources failed", errors, bars: [] }, 502);
  },
};
