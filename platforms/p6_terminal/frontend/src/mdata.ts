// Data access for the multi-asset terminal. Works in three deployments:
//  - Vercel:    /api/data (proxy to the scan outputs) -> falls back to the static copy bundled at build (/data/...)
//  - local:     qterminal serve exposes the same /api/data and /api/chart routes
//  - offline:   static /data only
import { useEffect, useState } from "react";
import type { Json } from "./api";

const cache = new Map<string, { t: number; v: unknown }>();

export async function loadData<T = Json>(f: string, maxAgeMs = 60_000): Promise<T & { _source?: string }> {
  const hit = cache.get(f);
  if (hit && Date.now() - hit.t < maxAgeMs) return hit.v as T & { _source?: string };
  const tries = [`/api/data?f=${encodeURIComponent(f)}`, `/data/${f}`];
  let lastErr = "";
  for (const url of tries) {
    try {
      const r = await fetch(url);
      if (!r.ok) {
        lastErr = `${url}: HTTP ${r.status}`;
        continue;
      }
      const v = (await r.json()) as T & { _source?: string };
      v._source = url.startsWith("/api") ? "live data service" : "bundled copy (data service unreachable)";
      cache.set(f, { t: Date.now(), v });
      return v;
    } catch (e) {
      lastErr = `${url}: ${(e as Error).message}`;
    }
  }
  throw new Error(lastErr || "data unavailable");
}

export function useData<T = Json>(f: string | null, refreshMs = 120_000) {
  const [data, setData] = useState<(T & { _source?: string }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!f) return;
    let alive = true;
    const go = () => loadData<T>(f).then((d) => alive && (setData(d), setError(null))).catch((e) => alive && setError(String(e.message)));
    go();
    const id = setInterval(go, refreshMs);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [f, refreshMs]);
  return { data, error };
}

export interface ChartBar { time: number; open: number; high: number; low: number; close: number; volume: number | null }
export interface ChartResp { id: string; tf: string; provider: string; delay: string; fetched_at: string; last_bar: string | null; fallback: boolean; errors: string[]; bars: ChartBar[]; error?: string }

export async function loadChart(id: string, tf: string, from?: number, to?: number): Promise<ChartResp> {
  const q = new URLSearchParams({ id, tf });
  if (from) q.set("from", String(from));
  if (to) q.set("to", String(to));
  const r = await fetch(`/api/chart?${q}`);
  const j = (await r.json()) as ChartResp;
  if (!r.ok && !j.bars?.length) {
    // last resort for daily+ timeframes: bundled stored bars are not shipped (size); report honestly
    throw new Error(j.error ? `${j.error}: ${(j.errors ?? []).join(" | ")}` : `HTTP ${r.status}`);
  }
  return j;
}

export const GROUPS = ["Forex", "Stocks", "Indices", "Commodities", "Futures", "Crypto"] as const;
export const PROFILES = [
  ["scalping", "Scalping"],
  ["day", "Day trading"],
  ["swing", "Swing"],
  ["position", "Position"],
] as const;

export const dirLabel = (d: number) => (d > 0 ? "Bullish" : d < 0 ? "Bearish" : "Neutral");
export const dirTone = (d: number) => (d > 0 ? "pos" : d < 0 ? "neg" : "muted");
export const pct = (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? `${(v * 100).toFixed(d)}%` : "—");
export const num = (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }) : "—");
export const px = (v: unknown) => {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  const a = Math.abs(v);
  return v.toLocaleString(undefined, { maximumFractionDigits: a >= 1000 ? 2 : a >= 20 ? 3 : 5, minimumFractionDigits: a >= 1000 ? 2 : a >= 20 ? 2 : 4 });
};
export const ago = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return `${Math.round(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
};
