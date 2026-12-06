// Worker step (GitHub Actions, every scan): archives today's news items and the economic calendar
// so history survives beyond what the feeds keep. Never rewrites the past: items are merged by link,
// calendar events by (date, currency, title). Run: npx tsx scripts/archive_news.ts data/market
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fetchCalendar } from "../api/calendar.js";
import { fetchLive } from "../api/news.js";

const out = process.argv[2] ?? "data/market";
const read = (p: string, d: any) => (existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : d);
const write = (p: string, v: unknown) => writeFileSync(p, JSON.stringify(v, null, 1));

const now = Date.now();
const { items, status } = await fetchLive(now);
mkdirSync(join(out, "news"), { recursive: true });
const byDay = new Map<string, any[]>();
for (const it of items) {
  if (!it.published) continue;
  const d = it.published.slice(0, 10);
  const { title, link, published, description, source, sourceId, tier } = it;
  (byDay.get(d) ?? byDay.set(d, []).get(d)!).push({ title, link, published, description, source, sourceId, tier });
}
let added = 0;
for (const [d, list] of byDay) {
  const p = join(out, "news", `${d}.json`);
  const cur = read(p, { date: d, items: [] });
  const links = new Set(cur.items.map((x: any) => x.link));
  for (const x of list) if (!links.has(x.link)) { cur.items.push(x); links.add(x.link); added++; }
  cur.items.sort((a: any, b: any) => a.published.localeCompare(b.published));
  write(p, cur);
}
const idxP = join(out, "news", "index.json");
const idx = read(idxP, { days: [] as string[] });
idx.days = [...new Set([...idx.days, ...byDay.keys()])].sort();
idx.last_run = new Date(now).toISOString();
idx.feeds = status;
write(idxP, idx);

mkdirSync(join(out, "calendar"), { recursive: true });
const calP = join(out, "calendar", "events.json");
const cal = read(calP, { events: [] as any[] });
const cv = await fetchCalendar(now);
const m = new Map<string, any>(cal.events.map((e: any) => [`${e.date}|${e.currency}|${e.title}`, e]));
for (const e of cv.events) m.set(`${e.date}|${e.currency}|${e.title}`, { ...m.get(`${e.date}|${e.currency}|${e.title}`), ...e });
const events = [...m.values()].sort((a, b) => a.date.localeCompare(b.date));
write(calP, { updated: new Date(now).toISOString(), first_date: events[0]?.date ?? null, sources: cv.status, events });
console.log(`news: ${items.length} items fetched, ${added} new archived; feeds ok ${status.filter((s) => s.ok).length}/${status.length}; calendar ${events.length} events`);
