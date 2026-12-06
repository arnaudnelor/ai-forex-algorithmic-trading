// Vercel API tests (vitest). Upstream HTTP is mocked: payloads are SCHEMA FIXTURES, not recorded data.
import { afterEach, describe, expect, it, vi } from "vitest";
import { aggregate, fourHourKey, fromStored, parseYahoo, yearKey } from "../../api/_lib/bars";
import chart from "../../api/chart";
import data, { _test } from "../../api/data";

const yahoo = (ts: number[], c: (number | null)[]) => ({
  chart: { error: null, result: [{ meta: { currency: "USD", exchangeDataDelayedBy: 0 }, timestamp: ts,
    indicators: { quote: [{ open: c, high: c.map((x) => (x == null ? null : x + 1)), low: c.map((x) => (x == null ? null : x - 1)), close: c, volume: c.map(() => 10) }] } }] },
});

afterEach(() => vi.restoreAllMocks());

describe("bars", () => {
  it("drops missing prints instead of interpolating", () => {
    const { bars } = parseYahoo(yahoo([1, 2, 3], [10, null, 12]));
    expect(bars.map((b) => b.close)).toEqual([10, 12]);
  });
  it("aggregates 4h and yearly buckets correctly", () => {
    const h = Array.from({ length: 8 }, (_, i) => ({ time: 1704067200 + i * 3600, open: i, high: i + 0.5, low: i - 0.5, close: i + 0.2, volume: 1 }));
    const a = aggregate(h, fourHourKey);
    expect(a).toHaveLength(2);
    expect(a[0]).toMatchObject({ open: 0, high: 3.5, low: -0.5, close: 3.2, volume: 4 });
    const m = [Date.UTC(2023, 10, 1), Date.UTC(2023, 11, 1), Date.UTC(2024, 0, 1)].map((t, i) => ({ time: t / 1000, open: i, high: i + 1, low: i - 1, close: i, volume: null }));
    expect(aggregate(m, yearKey).map((b) => new Date(b.time * 1000).getUTCFullYear())).toEqual([2023, 2024]);
  });
  it("converts stored daily rows to weekly", () => {
    const rows = [0, 1, 2, 3, 4, 7].map((d) => [Date.UTC(2024, 0, 1 + d) / 1000, 1, 2, 0.5, 1 + d, null]);
    const w = fromStored(rows, "1w");
    expect(w).toHaveLength(2);
    expect(w[0].close).toBe(5);
  });
});

describe("/api/chart", () => {
  const req = (q: string) => new Request(`https://x.test/api/chart?${q}`, { headers: { "x-forwarded-for": `1.2.3.${Math.floor(Math.random() * 250)}` } });
  it("validates input", async () => {
    expect((await chart.fetch(req("id=NOPE&tf=1d"))).status).toBe(400);
    expect((await chart.fetch(req("id=EURUSD&tf=2h"))).status).toBe(400);
    expect((await chart.fetch(req("id=EURUSD&tf=1d&from=abc"))).status).toBe(400);
  });
  it("serves yahoo bars with provider and delay labels", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(yahoo([1704067200, 1704153600], [1.1, 1.2])))));
    const r = await chart.fetch(req("id=EURUSD&tf=1d&from=1704067200&to=1704240000"));
    const j = await r.json();
    expect(r.status).toBe(200);
    expect(j.provider).toBe("yahoo");
    expect(j.delay).toContain("delayed");
    expect(j.delay).not.toContain("real-time");
    expect(j.bars).toHaveLength(2);
  });
  it("asks Yahoo for explicit dates on daily charts and rejects downsampled (monthly) answers", async () => {
    const months = Array.from({ length: 20 }, (_, i) => Date.UTC(2024, i, 1) / 1000);
    const f = vi.fn(async (url: string) => url.includes("raw.githubusercontent")
      ? new Response("nope", { status: 404 })
      : new Response(JSON.stringify(yahoo(months, months.map(() => 1.1)))));
    vi.stubGlobal("fetch", f);
    const r = await chart.fetch(req("id=AAPL&tf=1d"));
    expect(String(f.mock.calls[0][0])).toContain("period1=");
    expect(r.status).toBe(502);                       // coarse bars refused, no stored fallback in this test
    expect((await r.json()).error ?? "").toBeTruthy();
  });
  it("falls back to stored daily bars when yahoo fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      String(url).includes("yahoo") ? new Response("blocked", { status: 429 })
        : new Response(JSON.stringify({ provider: "yahoo", fetched_at: "2026-12-05", bars: [[1704067200, 1, 2, 0.5, 1.5, 100]] }))));
    const j = await (await chart.fetch(req("id=GC&tf=1d"))).json();
    expect(j.fallback).toBe(true);
    expect(j.provider).toContain("stored daily bars");
    expect(j.errors[0]).toContain("429");
  });
  it("reports failure honestly when every source fails (intraday has no fallback)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("down", { status: 500 })));
    const r = await chart.fetch(req("id=EURUSD&tf=5m"));
    expect(r.status).toBe(502);
    expect((await r.json()).bars).toEqual([]);
  });
});

describe("/api/data", () => {
  it("only serves whitelisted files", () => {
    for (const ok of ["latest.json", "snapshots/2026-12-05.json", "snapshots/index.json", "bars/D1/EURUSD.json", "research.json"]) expect(_test.ALLOWED.test(ok)).toBe(true);
    for (const bad of ["../secret", "bars/D1/../../x.json", "latest.json?x", ".env", "snapshots/2026-12-05.json/../../a"]) expect(_test.ALLOWED.test(bad)).toBe(false);
  });
  it("proxies upstream", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"as_of":"x"}')));
    const r = await data.fetch(new Request("https://x.test/api/data?f=latest.json"));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ as_of: "x" });
  });
});

describe("/api/chart hourly aggregation (24h markets)", () => {
  const req = (q: string) => new Request(`https://x.test/api/chart?${q}`, { headers: { "x-forwarded-for": `9.9.9.${Math.floor(Math.random() * 250)}` } });
  it("builds daily bars from real hourly bars when Yahoo has no daily series", async () => {
    const t0 = Date.UTC(2026, 11, 1) / 1000;
    const hours = Array.from({ length: 48 }, (_, k) => t0 + 3600 * k);
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (String(url).includes("interval=60m")) return new Response(JSON.stringify(yahoo(hours, hours.map((_, k) => 7 + k / 1000))));
      if (String(url).includes("query1")) return new Response(JSON.stringify(yahoo([t0], [7])));
      return new Response("no", { status: 404 });
    }));
    const r = await chart.fetch(req("id=USDCNH&tf=1d"));
    const j = await r.json();
    expect(r.status).toBe(200);
    expect(j.provider).toMatch(/aggregated from hourly/);
    expect(j.bars).toHaveLength(2);
    expect(j.bars[0].close).toBeCloseTo(7.023);
  });
  it("never aggregates exchange-traded instruments", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (String(url).includes("query1") ? new Response(JSON.stringify(yahoo([Date.UTC(2026, 11, 1) / 1000], [100]))) : new Response("no", { status: 404 }))));
    const r = await chart.fetch(req("id=AAPL&tf=1d"));
    expect(r.status).toBe(502);
  });
});
