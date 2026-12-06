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
export interface ChartResp { id: string; tf: string; provider: string; delay: string; fetched_at: string; last_bar: string | null; first_bar?: string | null; first_available?: string | null;
  history_limit_days?: number | null; note?: string | null; exchange_tz?: string | null; fallback: boolean; errors: string[]; bars: ChartBar[]; error?: string }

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
  ["day", "Intraday"],
  ["swing", "Swing"],
  ["position", "Position"],
] as const;

export const dirLabel = (d: number) => (d > 0 ? "Haussier" : d < 0 ? "Baissier" : "Neutre");
/** order side wording for opportunity sheets */
export const side = (d: number | string) => (d === 1 || d === "Bullish" ? "BUY" : d === -1 || d === "Bearish" ? "SELL" : "WAIT");
export const GROUP_FR: Record<string, string> = { Forex: "Forex", Stocks: "Actions", Indices: "Indices", Commodities: "Matières premières", Futures: "Futures", Crypto: "Cryptomonnaies" };
export const PROFILE_FR: Record<string, string> = { scalping: "Scalping", day: "Intraday", swing: "Swing trading", position: "Position trading" };

/** generic cached JSON fetch for the API routes (news, calendar) */
const jcache = new Map<string, { t: number; v: unknown }>();
export async function getJson<T = Json>(url: string, maxAgeMs = 120_000): Promise<T> {
  const hit = jcache.get(url);
  if (hit && Date.now() - hit.t < maxAgeMs) return hit.v as T;
  const r = await fetch(url);
  const v = await r.json();
  if (!r.ok) throw new Error((v as Json)?.error ?? `HTTP ${r.status}`);
  jcache.set(url, { t: Date.now(), v });
  return v as T;
}
export function useJson<T = Json>(url: string | null, refreshMs = 300_000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!url) return;
    let alive = true;
    const go = () => {
      setLoading(true);
      getJson<T>(url).then((d) => alive && (setData(d), setError(null))).catch((e) => alive && setError(String(e.message))).finally(() => alive && setLoading(false));
    };
    go();
    const id = setInterval(go, refreshMs);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [url, refreshMs]);
  return { data, error, loading };
}
export const dirTone = (d: number) => (d > 0 ? "pos" : d < 0 ? "neg" : "muted");
export const pct = (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? `${(v * 100).toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d })} %` : "—");
export const num = (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? v.toLocaleString("fr-FR", { maximumFractionDigits: d, minimumFractionDigits: d }) : "—");
export const px = (v: unknown) => {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  const a = Math.abs(v);
  return v.toLocaleString("fr-FR", { maximumFractionDigits: a >= 1000 ? 2 : a >= 20 ? 3 : 5, minimumFractionDigits: a >= 1000 ? 2 : a >= 20 ? 2 : 4 });
};
export const ago = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 0) return "à venir";
  if (s < 90) return `il y a ${Math.round(s)} s`;
  if (s < 5400) return `il y a ${Math.round(s / 60)} min`;
  if (s < 172800) return `il y a ${Math.round(s / 3600)} h`;
  return `il y a ${Math.round(s / 86400)} j`;
};
