// Shared helpers for the Vercel functions: validation, rate limiting, JSON responses, upstream fetch.
import { UNIVERSE, type UInst } from "./universe.generated.js";

export const BY_ID: Map<string, UInst> = new Map(UNIVERSE.map((u) => [u.id, u]));
export const DATA_BASE_URL =
  process.env.DATA_BASE_URL ?? "https://raw.githubusercontent.com/arnaudnelor/ai-forex-algorithmic-trading/main/data/market";

export function json(body: unknown, status = 200, cacheSeconds = 0, extra: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": cacheSeconds > 0 ? `public, s-maxage=${cacheSeconds}, stale-while-revalidate=${cacheSeconds * 4}` : "no-store",
      "x-content-type-options": "nosniff",
      ...extra,
    },
  });
}

export function err(status: number, message: string): Response {
  return json({ error: message }, status);
}

// Best-effort per-instance token bucket (serverless instances are ephemeral; Vercel's platform
// protections remain the primary defence). 120 requests / minute / IP.
const buckets = new Map<string, { tokens: number; ts: number }>();
export function rateLimited(req: Request, perMinute = 120): boolean {
  const ip = (req.headers.get("x-forwarded-for") ?? "unknown").split(",")[0].trim();
  const now = Date.now();
  const b = buckets.get(ip) ?? { tokens: perMinute, ts: now };
  b.tokens = Math.min(perMinute, b.tokens + ((now - b.ts) / 60000) * perMinute);
  b.ts = now;
  if (b.tokens < 1) {
    buckets.set(ip, b);
    return true;
  }
  b.tokens -= 1;
  buckets.set(ip, b);
  if (buckets.size > 5000) buckets.clear();
  return false;
}

export async function fetchWithTimeout(url: string, ms = 8000, init: RequestInit = {}): Promise<Response> {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), ms);
  try {
    return await fetch(url, {
      ...init,
      signal: ac.signal,
      headers: { "user-agent": "Mozilla/5.0 (QuantForge terminal; personal research)", ...(init.headers ?? {}) },
    });
  } finally {
    clearTimeout(t);
  }
}
