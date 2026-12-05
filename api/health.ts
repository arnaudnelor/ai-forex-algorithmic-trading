// GET /api/health - deployment liveness + data freshness (never exposes secrets).
import { DATA_BASE_URL, fetchWithTimeout, json } from "./_lib/core.js";
import { UNIVERSE } from "./_lib/universe.generated.js";

export default {
  async fetch(): Promise<Response> {
    let data: Record<string, unknown> = { reachable: false };
    try {
      const r = await fetchWithTimeout(`${DATA_BASE_URL}/status.json`, 5000);
      if (r.ok) {
        const s = await r.json();
        data = { reachable: true, last_scan: s.as_of, failures: (s.failures ?? []).length, fallbacks: (s.fallbacks ?? []).length };
      }
    } catch {
      /* reported as unreachable */
    }
    return json({ ok: true, service: "quantforge-terminal", universe: UNIVERSE.length, auth: Boolean(process.env.DASHBOARD_PASSWORD),
                  live_trading: "disabled (analysis & simulation only)", data, time: new Date().toISOString() }, 200, 30);
  },
};
