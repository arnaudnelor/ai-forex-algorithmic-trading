// Bar parsing and aggregation (pure functions, unit-tested).
export interface Bar { time: number; open: number; high: number; low: number; close: number; volume: number | null }

export const TIMEFRAMES: Record<string, { interval: string; range: string; aggregate?: "4h" | "year"; maxDays: number }> = {
  "1m": { interval: "1m", range: "7d", maxDays: 7 },
  "5m": { interval: "5m", range: "60d", maxDays: 60 },
  "15m": { interval: "15m", range: "60d", maxDays: 60 },
  "30m": { interval: "30m", range: "60d", maxDays: 60 },
  "1h": { interval: "60m", range: "730d", maxDays: 730 },
  "4h": { interval: "60m", range: "730d", aggregate: "4h", maxDays: 730 },
  "1d": { interval: "1d", range: "10y", maxDays: 3650 },  // range=max makes Yahoo downsample to monthly bars
  "1w": { interval: "1wk", range: "max", maxDays: 36500 },
  "1mo": { interval: "1mo", range: "max", maxDays: 36500 },
  "1y": { interval: "1mo", range: "max", aggregate: "year", maxDays: 36500 },
};

/** Yahoo v8 chart payload -> bars. Rows without a close are DROPPED (never interpolated). */
export function parseYahoo(payload: any): { bars: Bar[]; meta: Record<string, unknown> } {
  const res = payload?.chart?.result?.[0];
  if (!res || payload?.chart?.error) throw new Error(`yahoo: ${JSON.stringify(payload?.chart?.error ?? "empty")}`);
  const ts: number[] = res.timestamp ?? [];
  const q = res.indicators?.quote?.[0] ?? {};
  const bars: Bar[] = [];
  for (let i = 0; i < ts.length; i++) {
    const c = q.close?.[i];
    if (c == null || !isFinite(c)) continue;
    const o = q.open?.[i] ?? c, h = q.high?.[i] ?? c, l = q.low?.[i] ?? c;
    bars.push({ time: ts[i], open: o, high: Math.max(o, h, l, c), low: Math.min(o, h, l, c), close: c, volume: q.volume?.[i] ?? null });
  }
  return { bars, meta: res.meta ?? {} };
}

/** Group consecutive bars into buckets; only buckets that contain real bars are emitted. */
export function aggregate(bars: Bar[], key: (t: number) => number): Bar[] {
  const out: Bar[] = [];
  let cur: Bar | null = null;
  let k = NaN;
  for (const b of bars) {
    const kb = key(b.time);
    if (cur === null || kb !== k) {
      if (cur) out.push(cur);
      cur = { ...b, time: kb };
      k = kb;
    } else {
      cur.high = Math.max(cur.high, b.high);
      cur.low = Math.min(cur.low, b.low);
      cur.close = b.close;
      cur.volume = cur.volume == null && b.volume == null ? null : (cur.volume ?? 0) + (b.volume ?? 0);
    }
  }
  if (cur) out.push(cur);
  return out;
}

export const fourHourKey = (t: number) => Math.floor(t / 14400) * 14400; // UTC-aligned 4h buckets
export const yearKey = (t: number) => Date.UTC(new Date(t * 1000).getUTCFullYear(), 0, 1) / 1000;
export const weekKey = (t: number) => {
  const d = new Date(t * 1000);
  const day = (d.getUTCDay() + 6) % 7; // Monday = 0
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() - day) / 1000;
};
export const monthKey = (t: number) => {
  const d = new Date(t * 1000);
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000;
};

export function clip(bars: Bar[], from?: number, to?: number): Bar[] {
  return bars.filter((b) => (from == null || b.time >= from) && (to == null || b.time <= to));
}

/** Stored daily bars ([t,o,h,l,c,v] arrays) -> any timeframe >= 1d. */
export function fromStored(rows: (number | null)[][], tf: string): Bar[] {
  const d: Bar[] = rows
    .filter((r) => r[4] != null)
    .map((r) => ({ time: r[0] as number, open: (r[1] ?? r[4]) as number, high: (r[2] ?? r[4]) as number, low: (r[3] ?? r[4]) as number, close: r[4] as number, volume: (r[5] as number) ?? null }));
  if (tf === "1d") return d;
  if (tf === "1w") return aggregate(d, weekKey);
  if (tf === "1mo") return aggregate(d, monthKey);
  if (tf === "1y") return aggregate(d, yearKey);
  throw new Error("stored data only supports daily and higher timeframes");
}
