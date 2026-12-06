// Period engine: every date range in the terminal is a Period {from, to} in unix seconds, UTC.
// Weeks start on Monday (ISO 8601). Periods are inclusive of the whole last day (to = 23:59:59).
export interface Period { key: string; label: string; from: number; to: number }

const D = 86400;
const utc = (y: number, m: number, d: number) => Date.UTC(y, m, d) / 1000;
const ymd = (t: number) => {
  const x = new Date(t * 1000);
  return [x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate()] as const;
};
export const startOfDay = (t: number) => Math.floor(t / D) * D;
const endOf = (start: number) => start - 1; // last second before the next period starts
export const startOfWeek = (t: number) => {
  const s = startOfDay(t);
  return s - ((new Date(s * 1000).getUTCDay() + 6) % 7) * D;
};
const startOfMonth = (t: number) => {
  const [y, m] = ymd(t);
  return utc(y, m, 1);
};

export function dayPeriod(iso: string): Period {
  const f = Date.parse(iso + "T00:00:00Z") / 1000;
  return { key: `day:${iso}`, label: fmtDay(f), from: f, to: f + D - 1 };
}
export function weekPeriod(isoWeek: string): Period {
  // "2025-W10" -> Monday..Sunday of ISO week 10
  const [y, w] = isoWeek.split("-W").map(Number);
  const jan4 = utc(y, 0, 4);
  const mon = startOfWeek(jan4) + (w - 1) * 7 * D;
  return { key: `week:${isoWeek}`, label: `semaine ${w} ${y} (${fmtDay(mon, false)} → ${fmtDay(mon + 6 * D, false)})`, from: mon, to: mon + 7 * D - 1 };
}
export function monthPeriod(ym: string): Period {
  const [y, m] = ym.split("-").map(Number);
  const f = utc(y, m - 1, 1);
  return { key: `month:${ym}`, label: new Date(f * 1000).toLocaleDateString("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" }), from: f, to: endOf(utc(y, m, 1)) };
}
export function quarterPeriod(y: number, q: number): Period {
  return { key: `quarter:${y}-Q${q}`, label: `T${q} ${y}`, from: utc(y, (q - 1) * 3, 1), to: endOf(utc(y, q * 3, 1)) };
}
export function yearPeriod(y: number): Period {
  return { key: `year:${y}`, label: `année ${y}`, from: utc(y, 0, 1), to: endOf(utc(y + 1, 0, 1)) };
}
export function yearsPeriod(a: number, b: number): Period {
  const [x, y] = a <= b ? [a, b] : [b, a];
  return { key: `years:${x}-${y}`, label: `${x} → ${y}`, from: utc(x, 0, 1), to: endOf(utc(y + 1, 0, 1)) };
}
export function customPeriod(fromIso: string, toIso: string): Period {
  let f = Date.parse(fromIso + "T00:00:00Z") / 1000, t = Date.parse(toIso + "T00:00:00Z") / 1000;
  if (t < f) [f, t] = [t, f];
  return { key: `custom:${fromIso}:${toIso}`, label: `${fmtDay(f)} → ${fmtDay(t)}`, from: f, to: t + D - 1 };
}

export const PRESETS: [string, string][] = [
  ["today", "Aujourd'hui"], ["yesterday", "Hier"], ["7d", "7 derniers jours"], ["14d", "14 derniers jours"], ["30d", "30 derniers jours"],
  ["90d", "90 derniers jours"], ["this_week", "Cette semaine"], ["prev_week", "Semaine précédente"], ["this_month", "Ce mois-ci"],
  ["prev_month", "Mois précédent"], ["3m", "3 derniers mois"], ["6m", "6 derniers mois"], ["ytd", "Cette année"], ["prev_year", "Année précédente"],
  ["3y", "3 dernières années"], ["5y", "5 dernières années"], ["all", "Depuis le début des données"],
];

export function preset(key: string, nowSec = Math.floor(Date.now() / 1000)): Period {
  const today = startOfDay(nowSec);
  const [y, m] = ymd(nowSec);
  const lbl = PRESETS.find((p) => p[0] === key)?.[1] ?? key;
  const P = (from: number, to: number): Period => ({ key, label: lbl, from, to });
  switch (key) {
    case "today": return P(today, nowSec);
    case "yesterday": return P(today - D, today - 1);
    case "7d": return P(today - 6 * D, nowSec);
    case "14d": return P(today - 13 * D, nowSec);
    case "30d": return P(today - 29 * D, nowSec);
    case "90d": return P(today - 89 * D, nowSec);
    case "this_week": return P(startOfWeek(nowSec), nowSec);
    case "prev_week": return P(startOfWeek(nowSec) - 7 * D, startOfWeek(nowSec) - 1);
    case "this_month": return P(startOfMonth(nowSec), nowSec);
    case "prev_month": return P(utc(y, m - 1, 1), startOfMonth(nowSec) - 1);
    case "3m": return P(utc(y, m - 3, ymd(nowSec)[2]), nowSec);
    case "6m": return P(utc(y, m - 6, ymd(nowSec)[2]), nowSec);
    case "ytd": return P(utc(y, 0, 1), nowSec);
    case "prev_year": return P(utc(y - 1, 0, 1), utc(y, 0, 1) - 1);
    case "3y": return P(utc(y - 3, m, ymd(nowSec)[2]), nowSec);
    case "5y": return P(utc(y - 5, m, ymd(nowSec)[2]), nowSec);
    case "all": return P(1, nowSec);
    default: return preset("6m", nowSec);
  }
}

/** Re-resolve rolling presets (they move with "now"); fixed periods are returned unchanged. */
export const resolve = (p: Period) => (PRESETS.some((x) => x[0] === p.key) ? preset(p.key) : p);

/** Period of equal length right before p (for "compare with previous period"). */
export const previousOf = (p: Period): Period => {
  const len = p.to - p.from + 1;
  return { key: `prev:${p.key}`, label: `période précédente (${fmtDay(p.from - len, false)} → ${fmtDay(p.from - 1, false)})`, from: p.from - len, to: p.from - 1 };
};
export const yearBefore = (p: Period): Period => {
  const shift = (t: number) => {
    const [y, m, d] = ymd(t);
    return utc(y - 1, m, d) + (t % D);
  };
  return { key: `yoy:${p.key}`, label: `même période un an plus tôt`, from: shift(p.from), to: shift(p.to) };
};

/* ---------------------------------------------------------------- formatting (fr-FR) */
export function fmtDay(t: number, weekday = true) {
  return new Date(t * 1000).toLocaleDateString("fr-FR", { weekday: weekday ? "short" : undefined, day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
/** "lun. 1 déc. 2025 14:30" in the viewer's timezone (or UTC), with the zone name. */
export function fmtStamp(t: number, intraday: boolean, tz?: string) {
  const o: Intl.DateTimeFormatOptions = { weekday: "short", day: "2-digit", month: "short", year: "numeric", timeZone: tz ?? "UTC" };
  if (intraday) Object.assign(o, { hour: "2-digit", minute: "2-digit", hour12: false, timeZoneName: "short" });
  return new Date(t * 1000).toLocaleString("fr-FR", o);
}
export const isoDay = (t: number) => new Date(t * 1000).toISOString().slice(0, 10);
export const describe = (p: Period) => `${p.from <= 86400 ? "début des données disponibles" : fmtDay(p.from)} → ${fmtDay(Math.min(p.to, Math.floor(Date.now() / 1000)))}`;
export const days = (p: Period) => Math.round((p.to - p.from + 1) / D);
