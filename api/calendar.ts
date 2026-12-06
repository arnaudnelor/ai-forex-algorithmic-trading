// GET /api/calendar[?from=YYYY-MM-DD&to=YYYY-MM-DD]
// Current & next week: Forex Factory weekly JSON (free, no key; forecast + previous, NO actual values).
// Past weeks: archive written by the scheduled worker (data/market/calendar/). Gaps are reported.
import { DATA_BASE_URL, err, fetchWithTimeout, json, rateLimited } from "./_lib/core.js";
import { parseFFCalendar, type CalEvent } from "./_lib/news.js";

const URLS = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json", "https://nfs.faireconomy.media/ff_calendar_nextweek.json"];

export async function fetchCalendar(_now = Date.now()) {
  const status: Record<string, unknown>[] = [];
  const events: CalEvent[] = [];
  await Promise.all(URLS.map(async (url) => {
    try {
      const r = await fetchWithTimeout(url, 6000);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const ev = parseFFCalendar(await r.json());
      events.push(...ev);
      status.push({ url, ok: true, events: ev.length });
    } catch (e) {
      status.push({ url, ok: false, error: String((e as Error).message).slice(0, 100) });
    }
  }));
  return { events, status };
}

const key = (e: CalEvent) => `${e.date}|${e.currency}|${e.title}`;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export default {
  async fetch(request: Request): Promise<Response> {
    if (rateLimited(request, 60)) return err(429, "rate limit exceeded");
    const u = new URL(request.url);
    const from = u.searchParams.get("from"), to = u.searchParams.get("to");
    if ((from && !DAY.test(from)) || (to && !DAY.test(to))) return err(400, "from/to must be YYYY-MM-DD");
    const now = Date.now();
    const live = await fetchCalendar(now);
    let archive: CalEvent[] = [];
    let archiveNote = "archive pas encore disponible";
    try {
      const r = await fetchWithTimeout(`${DATA_BASE_URL}/calendar/events.json`, 5000);
      if (r.ok) {
        const j = await r.json();
        archive = j.events ?? [];
        archiveNote = `archive depuis le ${String(j.first_date ?? "?").slice(0, 10)} (${archive.length} événements)`;
      }
    } catch {
      /* noted */
    }
    const all = new Map<string, CalEvent>();
    for (const e of [...archive, ...live.events]) all.set(key(e), { ...all.get(key(e)), ...e });
    const fromT = from ? Date.parse(from + "T00:00:00Z") : -Infinity, toT = to ? Date.parse(to + "T23:59:59Z") : Infinity;
    const events = [...all.values()].filter((e) => Date.parse(e.date) >= fromT && Date.parse(e.date) <= toT).sort((a, b) => a.date.localeCompare(b.date));
    const dates = [...all.values()].map((e) => e.date).sort();
    return json({
      generated_at: new Date(now).toISOString(), sources: live.status, archive: archiveNote,
      available: { first: dates[0] ?? null, last: dates[dates.length - 1] ?? null },
      limitations: "Source gratuite : prévision et valeur précédente uniquement. La valeur publiée et l'écart à la prévision ne sont pas fournis par ce flux et sont donc affichés comme indisponibles. L'historique n'existe qu'à partir de la première semaine archivée.",
      events,
    }, 200, 900);
  },
};
