// GET /api/news[?from=YYYY-MM-DD&to=YYYY-MM-DD]
// Live: fetches the authorised RSS/Atom feeds now (edge-cached 5 min), classifies and de-duplicates.
// History: older days come from the archive written by the scheduled worker (data/market/news/).
// Every feed reports its own status; a failing feed is listed as failing, never filled in.
import { DATA_BASE_URL, err, fetchWithTimeout, json, rateLimited } from "./_lib/core.js";
import { analyse, cluster, FEEDS, parseFeed, UNAVAILABLE_SOURCES, volatilityWatch, type Analysed, type CalEvent } from "./_lib/news.js";
import { fetchCalendar } from "./calendar.js";

export async function fetchLive(now = Date.now()) {
  const status: Record<string, unknown>[] = [];
  const items: Analysed[] = [];
  await Promise.all(FEEDS.map(async (f) => {
    const t0 = Date.now();
    try {
      const r = await fetchWithTimeout(f.url, 6000, { headers: { accept: "application/rss+xml, application/xml, text/xml, */*" } });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const parsed = parseFeed(await r.text(), f);
      if (!parsed.length) throw new Error("feed returned no parseable items");
      parsed.forEach((p) => items.push(analyse(p, now)));
      const latest = parsed.map((p) => p.published).filter(Boolean).sort().pop() ?? null;
      status.push({ id: f.id, name: f.name, tier: f.tier, ok: true, items: parsed.length, latest, ms: Date.now() - t0 });
    } catch (e) {
      status.push({ id: f.id, name: f.name, tier: f.tier, ok: false, error: String((e as Error).message).slice(0, 120), ms: Date.now() - t0 });
    }
  }));
  return { items, status: status.sort((a, b) => String(a.name).localeCompare(String(b.name))) };
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export default {
  async fetch(request: Request): Promise<Response> {
    if (rateLimited(request, 60)) return err(429, "rate limit exceeded");
    const u = new URL(request.url);
    const from = u.searchParams.get("from"), to = u.searchParams.get("to");
    if ((from && !DAY.test(from)) || (to && !DAY.test(to))) return err(400, "from/to must be YYYY-MM-DD");
    const now = Date.now();
    const today = new Date(now).toISOString().slice(0, 10);
    const fromT = from ? Date.parse(from + "T00:00:00Z") : now - 3 * 86400_000;
    const toT = to ? Date.parse(to + "T23:59:59Z") : now;
    if (toT < fromT) return err(400, "to is before from");
    if (toT - fromT > 92 * 86400_000) return err(400, "period limited to 92 days per request");

    const live = toT >= now - 4 * 86400_000 ? await fetchLive(now) : { items: [] as Analysed[], status: [] };
    // archived days inside the window (worker output); missing days are reported, not invented
    const archived: Analysed[] = [];
    const missing: string[] = [];
    const days: string[] = [];
    for (let t = fromT; t <= toT; t += 86400_000) days.push(new Date(t).toISOString().slice(0, 10));
    await Promise.all(days.filter((d) => d <= today).map(async (d) => {
      try {
        const r = await fetchWithTimeout(`${DATA_BASE_URL}/news/${d}.json`, 5000);
        if (!r.ok) throw new Error(String(r.status));
        const j = await r.json();
        (j.items ?? []).forEach((x: Analysed) => archived.push(analyse(x, now)));
      } catch {
        missing.push(d);
      }
    }));
    const inWindow = [...live.items, ...archived].filter((x) => {
      const t = Date.parse(x.published ?? "");
      return Number.isFinite(t) ? t >= fromT && t <= toT : toT >= now - 86400_000;
    });
    const clusters = cluster(inWindow);
    let events: CalEvent[] = [];
    try {
      events = (await fetchCalendar(now)).events;
    } catch {
      /* calendar reported by its own endpoint */
    }
    return json({
      generated_at: new Date(now).toISOString(), period: { from: new Date(fromT).toISOString(), to: new Date(toT).toISOString() },
      counts: { articles: inWindow.length, events_after_dedup: clusters.length, live_items: live.items.length, archived_items: archived.length },
      archive_missing_days: missing.sort(), feeds: live.status, unavailable_sources: UNAVAILABLE_SOURCES,
      clusters, volatility_watch: volatilityWatch(events, clusters, now),
      method: "Titres et descriptions des éditeurs issus de flux RSS/Atom publics. Catégories, instruments liés, importance et ton sont déterminés par des règles de mots-clés documentées dans le code ; le ton ne décrit que la formulation du titre. Les articles sur un même événement sont regroupés (similarité des titres sur 36 h).",
    }, 200, 300);
  },
};
