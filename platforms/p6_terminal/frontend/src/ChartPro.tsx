// MT4/MT5-style interactive chart: timeframes 1m..1y, candlesticks + volume, overlays (SMA/EMA/
// Bollinger/VWAP), oscillator panes (RSI/MACD/ATR) with synchronised time scales, crosshair,
// zoom/scroll, date navigation, and entry/stop/target lines from the opportunity engine.
import { useEffect, useMemo, useRef, useState } from "react";
import { createChart, CrosshairMode, ColorType, LineStyle, type IChartApi, type UTCTimestamp } from "lightweight-charts";
import { atr, bollinger, ema, macd, rsi, sma, vwap, type Num } from "./indicators";
import { loadChart, px, type ChartBar, type ChartResp } from "./mdata";

export const TFS = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo", "1y"] as const;
const OVERLAYS = ["SMA20", "SMA50", "SMA200", "EMA20", "EMA50", "BB", "VWAP"] as const;
const PANES = ["RSI", "MACD", "ATR"] as const;
const COLORS: Record<string, string> = { SMA20: "#f2a93b", SMA50: "#4c8dff", SMA200: "#c77dff", EMA20: "#2bd4c0", EMA50: "#ff7aa2", VWAP: "#ffd166", BB: "#8796a8" };

const base = (h: number) => ({
  height: h,
  layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#9aa7b8", fontSize: 11 },
  grid: { vertLines: { color: "rgba(255,255,255,0.04)" }, horzLines: { color: "rgba(255,255,255,0.04)" } },
  crosshair: { mode: CrosshairMode.Normal },
  rightPriceScale: { borderColor: "rgba(255,255,255,0.1)" },
  timeScale: { borderColor: "rgba(255,255,255,0.1)", timeVisible: true, secondsVisible: false },
  autoSize: true,
});

// whitespace points (time only) keep every pane on the same logical index as the candles,
// so synchronised zoom/scroll stays aligned while indicators warm up
const line = (t: number[], v: Num[]) => t.map((time, i) => (v[i] == null ? { time: time as UTCTimestamp } : { time: time as UTCTimestamp, value: v[i] as number }));

export interface PlanLines { entry?: number; stop?: number; target?: number; label?: string }

export function ChartPro({ id, plan, initialTf = "1d" }: { id: string; plan?: PlanLines | null; initialTf?: string }) {
  const [tf, setTf] = useState(initialTf);
  const [resp, setResp] = useState<ChartResp | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [ov, setOv] = useState<Set<string>>(new Set(["SMA50", "SMA200"]));
  const [panes, setPanes] = useState<Set<string>>(new Set(["RSI"]));
  const [range, setRange] = useState<{ from?: number; to?: number; label: string }>({ label: "Latest" });
  const [dateA, setDateA] = useState("");
  const [dateB, setDateB] = useState("");
  const mainRef = useRef<HTMLDivElement>(null);
  const paneRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const [hover, setHover] = useState<ChartBar | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    loadChart(id, tf, range.from && ["1d", "1w", "1mo", "1y"].includes(tf) ? range.from - 86400 * 400 : undefined, undefined)
      .then((r) => alive && setResp(r))
      .catch((e) => alive && (setError(String(e.message)), setResp(null)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [id, tf, range.from]);

  const bars = resp?.bars ?? [];
  const calc = useMemo(() => {
    const t = bars.map((b) => b.time), c = bars.map((b) => b.close), h = bars.map((b) => b.high), l = bars.map((b) => b.low);
    return { t, c, h, l, v: bars.map((b) => b.volume) };
  }, [bars]);

  useEffect(() => {
    if (!mainRef.current || !bars.length) return;
    const charts: IChartApi[] = [];
    const main = createChart(mainRef.current, base(mainRef.current.clientWidth < 600 ? 300 : 420));
    charts.push(main);
    const cs = main.addCandlestickSeries({ upColor: "#2bb673", downColor: "#e5484d", borderVisible: false, wickUpColor: "#2bb673", wickDownColor: "#e5484d" });
    cs.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
    if (bars.some((b) => b.volume)) {
      const vs = main.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" } });
      main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      vs.setData(bars.filter((b) => b.volume != null).map((b) => ({ time: b.time as UTCTimestamp, value: b.volume as number, color: b.close >= b.open ? "rgba(43,182,115,0.35)" : "rgba(229,72,77,0.35)" })));
    }
    const { t, c, h, l, v } = calc;
    const add = (name: string, vals: Num[], width: 1 | 2 = 1, style: LineStyle = LineStyle.Solid) =>
      main.addLineSeries({ color: COLORS[name], lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false }).setData(line(t, vals));
    if (ov.has("SMA20")) add("SMA20", sma(c, 20));
    if (ov.has("SMA50")) add("SMA50", sma(c, 50));
    if (ov.has("SMA200")) add("SMA200", sma(c, 200));
    if (ov.has("EMA20")) add("EMA20", ema(c, 20));
    if (ov.has("EMA50")) add("EMA50", ema(c, 50));
    if (ov.has("BB")) {
      const bb = bollinger(c, 20, 2);
      add("BB", bb.upper, 1, LineStyle.Dashed);
      add("BB", bb.mid, 1, LineStyle.Dotted);
      add("BB", bb.lower, 1, LineStyle.Dashed);
    }
    if (ov.has("VWAP") && ["1m", "5m", "15m", "30m", "1h"].includes(tf)) add("VWAP", vwap(t, h, l, c, v), 2);
    if (plan) {
      const pl = (price: number | undefined, color: string, title: string) =>
        price != null && cs.createPriceLine({ price, color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title });
      pl(plan.entry, "#4c8dff", "ENTRY");
      pl(plan.stop, "#e5484d", "STOP");
      pl(plan.target, "#2bb673", "TARGET");
      if (plan.entry != null) {
        cs.setMarkers([{ time: bars[bars.length - 1].time as UTCTimestamp, position: "belowBar", color: "#4c8dff", shape: "arrowUp", text: plan.label ?? "setup" }]);
      }
    }
    main.subscribeCrosshairMove((p) => {
      const d = p.seriesData.get(cs) as { open: number; high: number; low: number; close: number } | undefined;
      setHover(d && p.time ? { time: p.time as number, open: d.open, high: d.high, low: d.low, close: d.close, volume: null } : null);
    });
    for (const p of PANES) {
      const el = paneRefs.current[p];
      if (!panes.has(p) || !el) continue;
      const ch = createChart(el, base(130));
      charts.push(ch);
      if (p === "RSI") {
        const s = ch.addLineSeries({ color: "#c77dff", lineWidth: 1, priceLineVisible: false });
        s.setData(line(t, rsi(c, 14)));
        s.createPriceLine({ price: 70, color: "#5a6676", lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: false, title: "" });
        s.createPriceLine({ price: 30, color: "#5a6676", lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: false, title: "" });
      } else if (p === "MACD") {
        const m = macd(c);
        ch.addHistogramSeries({ priceLineVisible: false }).setData(t.map((time, i) => ({ time: time as UTCTimestamp, value: m.hist[i], color: m.hist[i] >= 0 ? "#2bb67388" : "#e5484d88" })));
        ch.addLineSeries({ color: "#4c8dff", lineWidth: 1, priceLineVisible: false }).setData(line(t, m.line));
        ch.addLineSeries({ color: "#f2a93b", lineWidth: 1, priceLineVisible: false }).setData(line(t, m.signal));
      } else {
        ch.addLineSeries({ color: "#2bd4c0", lineWidth: 1, priceLineVisible: false }).setData(line(t, atr(h, l, c, 14)));
      }
    }
    // synchronise all panes on the main time scale (zoom / scroll)
    let syncing = false;
    for (const src of charts) {
      src.timeScale().subscribeVisibleLogicalRangeChange((r) => {
        if (syncing || !r) return;
        syncing = true;
        for (const dst of charts) if (dst !== src) dst.timeScale().setVisibleLogicalRange(r);
        syncing = false;
      });
    }
    if (range.from) {
      try {
        main.timeScale().setVisibleRange({ from: range.from as UTCTimestamp, to: (range.to ?? range.from + 86400) as UTCTimestamp });
      } catch {
        main.timeScale().fitContent();
      }
    } else {
      const n = bars.length;
      main.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 150), to: n + 3 });
    }
    return () => charts.forEach((ch) => ch.remove());
  }, [bars, calc, ov, panes, plan, range, tf]);

  const toggle = (set: Set<string>, setter: (s: Set<string>) => void, k: string) => {
    const n = new Set(set);
    n.has(k) ? n.delete(k) : n.add(k);
    setter(n);
  };
  const day = 86400;
  const now = Math.floor(Date.now() / 1000);
  const startOfDay = (t: number) => Math.floor(t / day) * day;
  const nav = (label: string, from?: number, to?: number) => setRange({ label, from, to });
  const last = bars.length ? bars[bars.length - 1] : null;
  const shown = hover ?? last;

  return (
    <div className="chartpro">
      <div className="toolbar">
        <div className="seg">{TFS.map((x) => <button key={x} className={x === tf ? "on" : ""} onClick={() => setTf(x)}>{x}</button>)}</div>
        <div className="seg">{OVERLAYS.map((x) => <button key={x} className={ov.has(x) ? "on" : ""} onClick={() => toggle(ov, setOv, x)}>{x}</button>)}</div>
        <div className="seg">{PANES.map((x) => <button key={x} className={panes.has(x) ? "on" : ""} onClick={() => toggle(panes, setPanes, x)}>{x}</button>)}</div>
      </div>
      <div className="toolbar">
        <div className="seg">
          <button className={range.label === "Latest" ? "on" : ""} onClick={() => nav("Latest")}>Latest</button>
          <button onClick={() => nav("Today", startOfDay(now), now)}>Today</button>
          <button onClick={() => nav("Yesterday", startOfDay(now) - day, startOfDay(now))}>Yesterday</button>
          <button onClick={() => nav("Last week", now - 7 * day, now)}>Week</button>
          <button onClick={() => nav("Last month", now - 31 * day, now)}>Month</button>
          <button onClick={() => nav("Last year", now - 365 * day, now)}>Year</button>
        </div>
        <span className="daterange">
          <input type="date" value={dateA} onChange={(e) => setDateA(e.target.value)} aria-label="from date" />
          <input type="date" value={dateB} onChange={(e) => setDateB(e.target.value)} aria-label="to date" />
          <button disabled={!dateA} onClick={() => {
            const a = Date.parse(dateA) / 1000, b = dateB ? Date.parse(dateB) / 1000 + day : a + day;
            nav(`${dateA}${dateB ? " → " + dateB : ""}`, a, b);
          }}>Go</button>
        </span>
      </div>
      <div className="ohlc">
        {shown ? <>
          <b>{id}</b> <span>O {px(shown.open)}</span> <span>H {px(shown.high)}</span> <span>L {px(shown.low)}</span> <span>C {px(shown.close)}</span>
          <span className="muted">{new Date(shown.time * 1000).toISOString().replace("T", " ").slice(0, 16)} UTC</span>
        </> : <span className="muted">{loading ? "loading…" : "no data"}</span>}
        <span className="grow" />
        {resp && <span className={`badge ${resp.fallback ? "warn" : "muted"}`} title={(resp.errors ?? []).join(" | ")}>{resp.provider} · {resp.delay}</span>}
        <span className="badge muted">view: {range.label}</span>
      </div>
      {error && <div className="error">Chart data unavailable for {id} {tf}: {error}. Intraday timeframes need the live data source; daily and higher fall back to stored bars.</div>}
      {!error && !loading && bars.length === 0 && <div className="note">No bars returned for this timeframe.</div>}
      {range.from && bars.length > 0 && !bars.some((b) => b.time >= range.from! && b.time <= (range.to ?? range.from! + day)) && (
        <div className="note">No real bars in {range.label} for {tf} (market closed or outside the provider's history for this timeframe). Nothing is interpolated.</div>
      )}
      <div ref={mainRef} className="chart" />
      {PANES.filter((p) => panes.has(p)).map((p) => (
        <div key={p}>
          <div className="pane-label">{p}{p === "RSI" ? " (14)" : p === "MACD" ? " (12,26,9)" : " (14)"}</div>
          <div ref={(el) => (paneRefs.current[p] = el)} className="chart" />
        </div>
      ))}
    </div>
  );
}
