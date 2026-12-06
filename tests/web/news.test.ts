import { describe, expect, it } from "vitest";
import { analyse, cluster, parseFeed, parseFFCalendar, volatilityWatch, type Feed } from "../../api/_lib/news";

const fed: Feed = { id: "fed", name: "Federal Reserve", url: "x", tier: "official" };
const cnbc: Feed = { id: "cnbc_top", name: "CNBC", url: "x", tier: "major" };
const mw: Feed = { id: "mw_top", name: "MarketWatch", url: "x", tier: "major" };

const rss = (items: [string, string, string, string?][]) => `<?xml version="1.0"?><rss><channel><title>t</title>${items
  .map(([t, l, d, desc]) => `<item><title><![CDATA[${t}]]></title><link>${l}</link><pubDate>${d}</pubDate><description>${desc ?? ""}</description></item>`).join("")}</channel></rss>`;

describe("feed parsing", () => {
  it("parses RSS items with CDATA, entities and dates; drops items without link", () => {
    const xml = rss([["Fed holds rates &amp; signals patience", "https://fed.gov/a", "Wed, 10 Dec 2025 19:00:00 GMT", "<p>The FOMC kept the target range…</p>"],
                     ["no link", "", "Wed, 10 Dec 2025 19:00:00 GMT"]]);
    const it = parseFeed(xml, fed);
    expect(it).toHaveLength(1);
    expect(it[0].title).toBe("Fed holds rates & signals patience");
    expect(it[0].published).toBe("2025-12-10T19:00:00.000Z");
    expect(it[0].description).toContain("FOMC");
  });
  it("parses Atom entries (link href, updated)", () => {
    const xml = `<feed><entry><title>ECB press release</title><link href="https://ecb.europa.eu/x"/><updated>2025-12-11T13:15:00Z</updated><summary>Monetary policy decisions</summary></entry></feed>`;
    const it = parseFeed(xml, { ...fed, id: "ecb", name: "ECB" });
    expect(it[0].link).toBe("https://ecb.europa.eu/x");
    expect(it[0].published).toBe("2025-12-11T13:15:00.000Z");
  });
});

describe("analysis", () => {
  const now = Date.parse("2025-12-10T20:00:00Z");
  it("maps a Fed decision to central banks, USD pairs, gold and US indices, with reasons", () => {
    const a = analyse(parseFeed(rss([["Fed cuts rates by 25 basis points, Powell signals pause", "https://x/1", "Wed, 10 Dec 2025 19:00:00 GMT"]]), fed)[0], now);
    expect(a.categories).toEqual(expect.arrayContaining(["Central Banks", "Interest Rates"]));
    expect(a.instruments.map((i) => i.id)).toEqual(expect.arrayContaining(["EURUSD", "GC", "IDX_GSPC"]));
    expect(a.instruments.find((i) => i.id === "GC")!.why).toMatch(/or \(taux réels/);
    expect(["high", "critical"]).toContain(a.importance);
    expect(a.reliability).toBe("very high");
    expect(a.age_hours).toBe(1);
    expect(a.impact).toMatch(/pas une prévision/);
  });
  it("never links an instrument without a matching keyword", () => {
    const a = analyse(parseFeed(rss([["Standard Chartered hit by digital banking outages", "https://x/3", "Wed, 10 Dec 2025 21:00:00 GMT"]]), cnbc)[0], now);
    expect(a.instruments.map((i) => i.id)).not.toContain("V");
    expect(a.instruments).toHaveLength(0);
  });
  it("links companies named in the headline and scores headline tone only", () => {
    const a = analyse(parseFeed(rss([["Nvidia shares plunge after earnings miss", "https://x/2", "Wed, 10 Dec 2025 21:00:00 GMT"]]), cnbc)[0], now);
    expect(a.instruments.map((i) => i.id)).toContain("NVDA");
    expect(a.categories).toContain("Corporate Earnings");
    expect(a.tone).toBe("negative");
  });
});

describe("de-duplication", () => {
  it("groups articles about the same event, keeps all sources and flags tone divergence", () => {
    const now = Date.parse("2025-12-10T22:00:00Z");
    const items = [
      ...parseFeed(rss([["Fed cuts interest rates by quarter point, signals fewer cuts ahead", "https://cnbc/1", "Wed, 10 Dec 2025 19:05:00 GMT"]]), cnbc),
      ...parseFeed(rss([["Fed cuts interest rates by a quarter point and signals fewer cuts", "https://mw/1", "Wed, 10 Dec 2025 19:10:00 GMT"]]), mw),
      ...parseFeed(rss([["Oil prices jump as OPEC extends output curbs", "https://mw/2", "Wed, 10 Dec 2025 15:00:00 GMT"]]), mw),
    ].map((x) => analyse(x, now));
    const c = cluster(items);
    expect(c).toHaveLength(2);
    const fedC = c.find((x) => x.lead.title.includes("Fed"))!;
    expect(fedC.sources).toHaveLength(2);
    expect(fedC.confirmations).toBe(2);
    expect(fedC.first_seen).toBe("2025-12-10T19:05:00.000Z");
  });
  it("does not merge unrelated headlines", () => {
    const now = Date.now();
    const c = cluster([
      ...parseFeed(rss([["Apple unveils new iPhone lineup", "https://a/1", new Date(now).toUTCString()]]), cnbc),
      ...parseFeed(rss([["Gold hits record as dollar weakens", "https://a/2", new Date(now).toUTCString()]]), cnbc),
    ].map((x) => analyse(x, now)));
    expect(c).toHaveLength(2);
  });
});

describe("calendar & volatility watch", () => {
  it("parses the weekly calendar without inventing actual values", () => {
    const ev = parseFFCalendar([{ title: "CPI m/m", country: "USD", date: "2025-12-10T08:30:00-05:00", impact: "High", forecast: "0.3%", previous: "0.4%" }]);
    expect(ev[0]).toMatchObject({ currency: "USD", country: "United States", impact: "high", forecast: "0.3%", previous: "0.4%", actual: null });
    expect(ev[0].date).toBe("2025-12-10T13:30:00.000Z");
  });
  it("flags instruments exposed to imminent high-impact events", () => {
    const now = Date.parse("2025-12-10T06:00:00Z");
    const ev = parseFFCalendar([
      { title: "CPI m/m", country: "USD", date: "2025-12-10T08:30:00-05:00", impact: "High" },
      { title: "Bank Holiday", country: "JPY", date: "2025-12-10T00:00:00-05:00", impact: "Holiday" },
    ]);
    const w = volatilityWatch(ev, [], now);
    expect(w.map((x) => x.id)).toContain("EURUSD");
    expect(w.map((x) => x.id)).not.toContain("IDX_N225");
    expect(w[0].risks).toContain("slippage on stops");
  });
});
