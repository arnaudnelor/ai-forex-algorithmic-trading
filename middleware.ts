// Vercel Routing Middleware: optional password protection for the whole terminal.
// Set DASHBOARD_PASSWORD (and optionally DASHBOARD_USER) in the Vercel project's environment
// variables to require HTTP Basic auth. Without it the site is public (data is public market data).
import { next } from "@vercel/functions";

export const config = { matcher: ["/((?!api/health|favicon.ico).*)"] };

function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

export default function middleware(request: Request) {
  const pass = process.env.DASHBOARD_PASSWORD;
  if (!pass) return next();
  const user = process.env.DASHBOARD_USER ?? "trader";
  const h = request.headers.get("authorization") ?? "";
  if (h.startsWith("Basic ")) {
    try {
      const [u, p] = atob(h.slice(6)).split(":");
      if (safeEqual(u ?? "", user) && safeEqual(p ?? "", pass)) return next();
    } catch {
      /* malformed header -> challenge */
    }
  }
  return new Response("Authentication required", { status: 401, headers: { "www-authenticate": 'Basic realm="QuantForge", charset="UTF-8"' } });
}
