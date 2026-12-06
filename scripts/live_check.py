"""Live check of the public deployment (run by .github/workflows/live-check.yml or locally).
Opens every page on desktop and mobile, records console/page errors, exercises the period picker,
calls the APIs and prints a JSON report. Screenshots go to ./live-check/ (uploaded as an artifact)."""
import asyncio, json, os, sys, time
from playwright.async_api import async_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("LIVE_URL", "https://ai-forex-algorithmic-trading.vercel.app")).rstrip("/")
PAGES = ["/", "/ranking", "/ranking?view=best", "/ranking?view=sheets", "/market/Forex", "/market/Stocks", "/market/Indices", "/market/Commodities",
         "/market/Futures", "/market/Crypto", "/charts", "/news", "/news?tab=calendar", "/news?tab=vol", "/news?tab=sources", "/research", "/risk",
         "/history", "/settings", "/instrument/EURUSD", "/instrument/USDCNH"]
os.makedirs("live-check", exist_ok=True)


async def main():
    rep = {"base": BASE, "pages": {}, "api": {}, "interactions": {}}
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for label, opts in (("desktop", {"viewport": {"width": 1440, "height": 1000}}), ("mobile", {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True})):
            ctx = await b.new_context(**opts, locale="fr-FR", timezone_id="America/Toronto")
            pg = await ctx.new_page()
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
            pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append("console: " + m.text[:200]))
            for path in PAGES if label == "desktop" else ["/", "/charts", "/news", "/ranking?view=sheets", "/settings"]:
                n0 = len(errs)
                t0 = time.time()
                await pg.goto(BASE + path, wait_until="load")
                await pg.wait_for_timeout(5000)
                body = await pg.inner_text("main")
                overflow = await pg.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
                rep["pages"][f"{label} {path}"] = {"ms": int((time.time() - t0) * 1000), "errors": errs[n0:], "chars": len(body), "h_overflow": overflow,
                                                   "has_error_box": await pg.locator(".error").count(), "snippet": body[:160].replace("\n", " | ")}
                await pg.screenshot(path=f"live-check/{label}_{path.strip('/').replace('/', '_').replace('?', '_').replace('=', '-') or 'home'}.png")
            await ctx.close()
        # interactions on desktop
        ctx = await b.new_context(viewport={"width": 1440, "height": 1000}, locale="fr-FR")
        pg = await ctx.new_page()
        await pg.goto(BASE + "/charts", wait_until="load"); await pg.wait_for_timeout(5000)
        it = rep["interactions"]
        for preset in ["Aujourd'hui", "Hier", "7 derniers jours", "30 derniers jours", "Cette semaine", "Semaine précédente", "Ce mois-ci", "Mois précédent", "Cette année", "Année précédente", "5 dernières années", "Depuis le début des données"]:
            await pg.click(".chartpro .period-btn"); await pg.click(f".period-presets button:text-is(\"{preset}\")"); await pg.wait_for_timeout(3500)
            it[f"preset {preset}"] = (await pg.inner_text(".periodline")).replace("\n", " | ")[:220]
        for mode, fill in [("Jour précis", ("input[type=date]", "2025-03-03")), ("Semaine", ("input[type=week]", "2025-W10")), ("Mois", ("input[type=month]", "2024-02"))]:
            await pg.click(".chartpro .period-btn"); await pg.click(f".period-exact button:text-is('{mode}')"); await pg.fill(".period-inputs " + fill[0], fill[1])
            await pg.click(".period-inputs button.primary"); await pg.wait_for_timeout(3500)
            it[f"exact {mode}"] = (await pg.inner_text(".periodline")).replace("\n", " | ")[:220]
        await pg.click(".chartpro .period-btn"); await pg.click(".period-exact button:text-is('Période personnalisée')")
        await pg.fill(".period-inputs label:has-text('Du') input", "2024-01-01"); await pg.fill(".period-inputs label:has-text('Au') input", "2024-12-31")
        await pg.click(".period-inputs button.primary"); await pg.wait_for_timeout(3500)
        it["custom 2024"] = (await pg.inner_text(".periodline")).replace("\n", " | ")[:220]
        it["custom 2024 stats"] = (await pg.inner_text(".pstats")).replace("\n", " | ")[:300] if await pg.locator(".pstats").count() else "no stats"
        for tf in ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo", "1y"]:
            await pg.click(".chartpro .period-btn"); await pg.click(".period-presets button:text-is(\"30 derniers jours\")"); await pg.wait_for_timeout(500)
            await pg.click(f".chartpro .seg button:text-is('{tf}')"); await pg.wait_for_timeout(4000)
            it[f"tf {tf}"] = {"ohlc": (await pg.inner_text(".chartpro .ohlc")).replace("\n", " ")[:160], "error": await pg.locator(".chartpro .error").count(), "note": await pg.locator(".chartpro .note").count()}
        await pg.screenshot(path="live-check/interact_last.png")
        await ctx.close()
        await b.close()
    import urllib.request
    for path in ["/api/health", "/api/news", "/api/calendar", "/api/chart?id=USDCNH&tf=1d", "/api/chart?id=NVDA&tf=1h", "/api/data?f=alerts.json"]:
        try:
            with urllib.request.urlopen(BASE + path, timeout=30) as r:
                j = json.loads(r.read())
            rep["api"][path] = {"status": r.status, "summary": {k: (v if not isinstance(v, (list, dict)) else (len(v) if isinstance(v, list) else list(v)[:6])) for k, v in j.items()}}
            if path == "/api/news":
                rep["api"][path]["feeds"] = [f"{'OK' if f['ok'] else 'ERR'} {f['id']} {f.get('items', f.get('error'))}" for f in j["feeds"]]
                rep["api"][path]["top"] = [[c["importance"], c["confirmations"], c["lead"]["source"], c["lead"]["title"][:80], [i["id"] for i in c["instruments"][:5]]] for c in j["clusters"][:12]]
                rep["api"][path]["multi_source"] = [[c["confirmations"], c["lead"]["title"][:70], [s["source"] for s in c["sources"]]] for c in j["clusters"] if c["confirmations"] > 1][:8]
                rep["api"][path]["vol_watch"] = j["volatility_watch"][:5]
            if path.startswith("/api/chart"):
                rep["api"][path]["provider"] = j.get("provider"); rep["api"][path]["bars"] = len(j.get("bars", [])); rep["api"][path]["note"] = j.get("note")
        except Exception as e:  # noqa: BLE001
            rep["api"][path] = {"error": str(e)[:200]}
    print("LIVE_CHECK_REPORT_BEGIN")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    print("LIVE_CHECK_REPORT_END")
    bad = [k for k, v in rep["pages"].items() if v["errors"] or v["h_overflow"]]
    print("pages with errors/overflow:", bad)


asyncio.run(main())
