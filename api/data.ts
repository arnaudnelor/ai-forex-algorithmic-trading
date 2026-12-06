// GET /api/data?f=latest.json  - proxies the scan outputs committed by the GitHub Action worker
// (data/market/*) with edge caching. Whitelisted paths only.
import { DATA_BASE_URL, err, fetchWithTimeout, json, rateLimited } from "./_lib/core.js";

const ALLOWED = /^(latest|status|rank_history|research|simulation|alerts|track_record|portfolio_risk|news_alerts)\.json$|^snapshots\/(index|\d{4}-\d{2}-\d{2})\.json$|^bars\/D1\/[A-Z0-9_]{1,16}\.json$|^news\/(index|\d{4}-\d{2}-\d{2})\.json$|^calendar\/events\.json$|^scans\/\d{4}-\d{2}-\d{2}\.json$/;

export default {
  async fetch(request: Request): Promise<Response> {
    if (rateLimited(request, 900)) return err(429, "rate limit exceeded"); // static, edge-cached files: generous per-IP budget
    const f = new URL(request.url).searchParams.get("f") ?? "";
    if (!ALLOWED.test(f)) return err(400, "file not allowed");
    try {
      const r = await fetchWithTimeout(`${DATA_BASE_URL}/${f}`, 8000);
      if (!r.ok) return err(r.status === 404 ? 404 : 502, `upstream HTTP ${r.status}`);
      const body = await r.text();
      const ttl = f.startsWith("snapshots/2") ? 86400 : 120; // past snapshots are immutable
      return new Response(body, { headers: { "content-type": "application/json; charset=utf-8", "cache-control": `public, s-maxage=${ttl}, stale-while-revalidate=600`,
                                               "x-data-source": DATA_BASE_URL.replace(/^https?:\/\//, "").split("/")[0] } });
    } catch (e) {
      return err(502, `upstream unavailable: ${String((e as Error).message).slice(0, 120)}`);
    }
  },
};

export const _test = { ALLOWED };
