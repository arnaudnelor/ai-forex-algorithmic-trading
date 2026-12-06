import { describe, expect, it } from "vitest";
import { customPeriod, dayPeriod, fmtStamp, monthPeriod, preset, previousOf, quarterPeriod, weekPeriod, yearBefore, yearPeriod, yearsPeriod } from "../../platforms/p6_terminal/frontend/src/period";

const iso = (t: number) => new Date(t * 1000).toISOString();
// Saturday 2026-12-05 15:00 UTC
const NOW = Date.UTC(2026, 11, 5, 15) / 1000;

describe("fixed periods", () => {
  it("day / custom ranges are inclusive of the last day", () => {
    const d = dayPeriod("2024-03-01");
    expect([iso(d.from), iso(d.to)]).toEqual(["2024-03-01T00:00:00.000Z", "2024-03-01T23:59:59.000Z"]);
    const c = customPeriod("2025-03-01", "2025-06-30");
    expect([iso(c.from), iso(c.to)]).toEqual(["2025-03-01T00:00:00.000Z", "2025-06-30T23:59:59.000Z"]);
    const r = customPeriod("2025-06-30", "2025-03-01"); // reversed input is normalised
    expect(r.from).toBe(c.from);
  });
  it("ISO weeks run Monday to Sunday", () => {
    const w = weekPeriod("2025-W10");
    expect([iso(w.from), iso(w.to)]).toEqual(["2025-03-03T00:00:00.000Z", "2025-03-09T23:59:59.000Z"]);
    const w1 = weekPeriod("2026-W01"); // ISO week 1 of 2026 starts Mon 29 Dec 2025
    expect(iso(w1.from)).toBe("2025-12-29T00:00:00.000Z");
  });
  it("months, quarters, years and multi-year spans", () => {
    expect(iso(monthPeriod("2024-02").to)).toBe("2024-02-29T23:59:59.000Z"); // leap year
    const q = quarterPeriod(2025, 2);
    expect([iso(q.from), iso(q.to)]).toEqual(["2025-04-01T00:00:00.000Z", "2025-06-30T23:59:59.000Z"]);
    const y = yearPeriod(2024);
    expect([iso(y.from), iso(y.to)]).toEqual(["2024-01-01T00:00:00.000Z", "2024-12-31T23:59:59.000Z"]);
    const ys = yearsPeriod(2025, 2020);
    expect([iso(ys.from), iso(ys.to)]).toEqual(["2020-01-01T00:00:00.000Z", "2025-12-31T23:59:59.000Z"]);
  });
});

describe("quick presets (relative to now)", () => {
  const p = (k: string) => [iso(preset(k, NOW).from), iso(preset(k, NOW).to)];
  it("days", () => {
    expect(p("today")).toEqual(["2026-12-05T00:00:00.000Z", "2026-12-05T15:00:00.000Z"]);
    expect(p("yesterday")).toEqual(["2026-12-04T00:00:00.000Z", "2026-12-04T23:59:59.000Z"]);
    expect(p("7d")[0]).toBe("2026-11-29T00:00:00.000Z");
    expect(p("30d")[0]).toBe("2026-11-06T00:00:00.000Z");
  });
  it("weeks, months, years", () => {
    expect(p("this_week")[0]).toBe("2026-11-30T00:00:00.000Z"); // Monday
    expect(p("prev_week")).toEqual(["2026-11-23T00:00:00.000Z", "2026-11-29T23:59:59.000Z"]);
    expect(p("this_month")[0]).toBe("2026-12-01T00:00:00.000Z");
    expect(p("prev_month")).toEqual(["2026-11-01T00:00:00.000Z", "2026-11-30T23:59:59.000Z"]);
    expect(p("3m")[0]).toBe("2026-09-05T00:00:00.000Z");
    expect(p("ytd")[0]).toBe("2026-01-01T00:00:00.000Z");
    expect(p("prev_year")).toEqual(["2025-01-01T00:00:00.000Z", "2025-12-31T23:59:59.000Z"]);
    expect(p("5y")[0]).toBe("2021-12-05T00:00:00.000Z");
  });
  it("prev-month across a year boundary", () => {
    const jan = Date.UTC(2027, 0, 10) / 1000;
    expect(iso(preset("prev_month", jan).from)).toBe("2026-12-01T00:00:00.000Z");
  });
});

describe("comparison periods & formatting", () => {
  it("previous period has the same length; year-before shifts dates", () => {
    const m = monthPeriod("2025-03");
    const prev = previousOf(m);
    expect(prev.to).toBe(m.from - 1);
    expect(prev.to - prev.from).toBe(m.to - m.from);
    expect(iso(yearBefore(m).from)).toBe("2024-03-01T00:00:00.000Z");
  });
  it("timestamps show weekday, date and time with zone", () => {
    const s = fmtStamp(Date.UTC(2025, 11, 1, 14, 30) / 1000, true, "UTC");
    expect(s).toMatch(/lun\./);
    expect(s).toMatch(/14:30/);
    expect(s).toMatch(/2025/);
    expect(fmtStamp(Date.UTC(2025, 11, 1) / 1000, false, "UTC")).not.toMatch(/:/);
  });
});

import { sessions } from "../../platforms/p6_terminal/frontend/src/sessions";
describe("market sessions", () => {
  const st = (iso: string) => Object.fromEntries(sessions(new Date(iso)).map((s) => [s.id, s.open]));
  it("weekend: forex & stocks closed, crypto open", () => {
    expect(st("2026-12-05T15:00:00Z")).toMatchObject({ fx: false, nyse: false, cme: false, crypto: true });
  });
  it("Sunday 17:00 New York opens forex; Monday 10:00 NY opens NYSE/TSX", () => {
    expect(st("2026-12-06T22:30:00Z").fx).toBe(true);     // Sun 17:30 EST
    expect(st("2026-12-07T15:00:00Z")).toMatchObject({ nyse: true, tsx: true, lse: true }); // Mon 10:00 EST / 15:00 London
    expect(st("2026-12-07T21:30:00Z")).toMatchObject({ nyse: false, cme: true });           // Mon 16:30 EST: stocks closed, Globex open
    expect(st("2026-12-07T22:30:00Z").cme).toBe(false);                                      // 16:30 Chicago = Globex daily break
  });
  it("Tokyo lunch break", () => {
    expect(st("2026-12-07T03:00:00Z").tse).toBe(false); // 12:00 JST
    expect(st("2026-12-07T04:00:00Z").tse).toBe(true);  // 13:00 JST
  });
});
