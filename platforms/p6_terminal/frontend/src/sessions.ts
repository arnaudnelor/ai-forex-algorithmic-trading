// Market session status from exchange-local clocks (Intl time zones). Regular sessions only;
// exchange holidays and early closes are NOT modelled (stated in the UI).
export interface Session { id: string; name: string; tz: string; open: boolean; detail: string }

function local(tz: string, now: Date) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: tz, weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now).map((x) => [x.type, x.value]));
  const dow = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(p.weekday);
  return { dow, min: (Number(p.hour) % 24) * 60 + Number(p.minute) };
}
const hm = (h: number, m = 0) => h * 60 + m;
const weekday = (d: number) => d >= 1 && d <= 5;

const DEFS: { id: string; name: string; tz: string; isOpen: (dow: number, min: number) => boolean; hours: string }[] = [
  { id: "fx", name: "Forex", tz: "America/New_York", hours: "dim. 17:00 → ven. 17:00 New York",
    isOpen: (d, m) => (d === 0 && m >= hm(17)) || (d >= 1 && d <= 4) || (d === 5 && m < hm(17)) },
  { id: "cme", name: "CME Globex (futures)", tz: "America/Chicago", hours: "dim.–ven. 17:00 → 16:00 Chicago, pause 16:00–17:00",
    isOpen: (d, m) => (d === 0 && m >= hm(17)) || (d >= 1 && d <= 4 && !(m >= hm(16) && m < hm(17))) || (d === 5 && m < hm(16)) },
  { id: "nyse", name: "New York (NYSE/Nasdaq)", tz: "America/New_York", hours: "lun.–ven. 9:30–16:00", isOpen: (d, m) => weekday(d) && m >= hm(9, 30) && m < hm(16) },
  { id: "tsx", name: "Toronto (TSX)", tz: "America/Toronto", hours: "lun.–ven. 9:30–16:00", isOpen: (d, m) => weekday(d) && m >= hm(9, 30) && m < hm(16) },
  { id: "lse", name: "Londres (LSE)", tz: "Europe/London", hours: "lun.–ven. 8:00–16:30", isOpen: (d, m) => weekday(d) && m >= hm(8) && m < hm(16, 30) },
  { id: "xetra", name: "Francfort (Xetra) / Paris", tz: "Europe/Berlin", hours: "lun.–ven. 9:00–17:30", isOpen: (d, m) => weekday(d) && m >= hm(9) && m < hm(17, 30) },
  { id: "tse", name: "Tokyo (TSE)", tz: "Asia/Tokyo", hours: "lun.–ven. 9:00–11:30, 12:30–15:30", isOpen: (d, m) => weekday(d) && ((m >= hm(9) && m < hm(11, 30)) || (m >= hm(12, 30) && m < hm(15, 30))) },
  { id: "hk", name: "Hong Kong (HKEX)", tz: "Asia/Hong_Kong", hours: "lun.–ven. 9:30–12:00, 13:00–16:00", isOpen: (d, m) => weekday(d) && ((m >= hm(9, 30) && m < hm(12)) || (m >= hm(13) && m < hm(16))) },
  { id: "crypto", name: "Crypto", tz: "UTC", hours: "24 h/24, 7 j/7", isOpen: () => true },
];

export function sessions(now = new Date()): Session[] {
  return DEFS.map((d) => {
    const l = local(d.tz, now);
    return { id: d.id, name: d.name, tz: d.tz, open: d.isOpen(l.dow, l.min), detail: d.hours };
  });
}
