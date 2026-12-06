// MT4/MT5-style chart synced with the global analysis period.
// Timeframes 1m..1y, candles / OHLC bars / line, volume, SMA/EMA/Bollinger/VWAP, RSI/MACD/ATR panes
// on a shared time axis, crosshair with weekday + date + time, navigation (pan, zoom, load more
// history, back to now, select a range on the chart), instrument & period comparison (% from start),
// plan lines and historical signal markers. Only real provider bars are drawn - gaps stay gaps.
import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, createChart, CrosshairMode, LineStyle, TickMarkType, type IChartApi, type ISeriesApi, type SeriesMarker, type Time, type UTCTimestamp } from "lightweight-charts";
import type { Json } from "./api";
import { atr, bollinger, ema, macd, rsi, sma, vwap, type Num } from "./indicators";
import { loadChart, num, pct, px, useData, type ChartBar, type ChartResp } from "./mdata";
import { customPeriod, describe, fmtStamp, isoDay, previousOf, yearBefore, type Period } from "./period";
import { PeriodPicker } from "./PeriodPicker";
import { tzOf, useStore } from "./store";

export const TFS = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo", "1y"] as const;
const TF_FR: Record<string, string> = { "1m": "1 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 h", "4h": "4 h", "1d": "1 jour", "1w": "1 sem.", "1mo": "1 mois", "1y": "1 an" };
const TF_SEC: Record<string, number> = { "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800, "1mo": 2629800, "1y": 31557600 };
const INTRADAY = new Set(["1m", "5m", "15m", "30m", "1h", "4h"]);
const OVERLAYS = ["SMA20", "SMA50", "SMA200", "EMA20", "EMA50", "BB", "VWAP"] as const;
const PANES = ["RSI", "MACD", "ATR"] as const;
const COLORS: Record<string, string> = { SMA20: "#f2a93b", SMA50: "#4c8dff", SMA200: "#c77dff", EMA20: "#2bd4c0", EMA50: "#ff7aa2", VWAP: "#ffd166", BB: "#8796a8" };
const CMP_COLORS = ["#4c8dff", "#f2a93b", "#2bd4c0", "#ff7aa2", "#c77dff"];
const WARMUP_BARS = 260;

const line = (t: number[], v: Num[]) => t.map((time, i) => (v[i] == null ? { time: time as UTCTimestamp } : { time: time as UTCTimestamp, value: v[i] as number }));

export interface PlanLines { entry?: number; stop?: number; target?: number; label?: string; direction?: string }

function fetchWindow(tf: string, p: Period, back: number) {
  const now = Math.floor(Date.now() / 1000);
  if (tf === "1mo" || tf === "1y") return { from: 1, to: undefined };
  const from = Math.max(1, p.from - WARMUP_BARS * TF_SEC[tf] * (tf === "1d" ? 1.45 : 1) - back);
  return { from: Math.floor(from), to: p.to >= now - 60 ? undefined : p.to };
}

function periodStats(bars: ChartBar[], p: Period, tf: string) {
  const inP = bars.filter((b) => b.time >= p.from && b.time <= p.to);
  if (inP.length < 2) return null;
  const c = inP.map((b) => b.close);
  const r = c.slice(1).map((x, i) => Math.log(x / c[i]));
  const mean = r.reduce((a, b) => a + b, 0) / r.length;
  const sd = Math.sqrt(r.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, r.length - 1));
  const perYear = tf === "1d" ? 252 : tf === "1w" ? 52 : tf === "1mo" ? 12 : tf === "1y" ? 1 : (252 * 24 * 3600) / TF_SEC[tf];
  let peak = c[0], mdd = 0;
  for (const x of c) {
    peak = Math.max(peak, x);
    mdd = Math.min(mdd, x / peak - 1);
  }
  const hi = inP.reduce((a, b) => (b.high > a.high ? b : a)), lo = inP.reduce((a, b) => (b.low < a.low ? b : a));
  const up = inP.filter((b, i) => i > 0 && b.close > inP[i - 1].close).length;
  return { n: inP.length, first: inP[0], last: inP[inP.length - 1], chg: c[c.length - 1] / c[0] - 1, hi, lo, vol: sd * Math.sqrt(perYear), mdd, upShare: up / (inP.length - 1) };
}

export function ChartPro({ id, plan, initialTf = "1d", title }: { id: string; plan?: PlanLines | null; initialTf?: string; title?: string }) {
  const { period, setPeriod, settings } = useStore();
  const tz = tzOf(settings);
  const [tf, setTf] = useState(initialTf);
  const [kind, setKind] = useState<"candles" | "ohlc" | "line">("candles");
  const [ov, setOv] = useState<Set<string>>(new Set(["SMA50", "SMA200"]));
  const [panes, setPanes] = useState<Set<string>>(new Set(["RSI"]));
  const [back, setBack] = useState(0);
  const [cmpIds, setCmpIds] = useState<string[]>([]);
  const [cmpAdd, setCmpAdd] = useState("");
  const [cmpPeriod, setCmpPeriod] = useState<"none" | "prev" | "yoy">("none");
  const [selecting, setSelecting] = useState<number | null | false>(false);
  const [resp, setResp] = useState<ChartResp | null>(null);
  const [extra, setExtra] = useState<Record<string, ChartBar[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [hover, setHover] = useState<{ bar: ChartBar; prev?: ChartBar } | null>(null);
  const mainRef = useRef<HTMLDivElement>(null);
  const paneRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const mainChart = useRef<IChartApi | null>(null);
  const latest = useData<Json>("latest.json", 300_000);
  const track = useData<Json>("track_record.json", 900_000);
  const universe: Json[] = latest.data?.instruments ?? [];
  const intraday = INTRADAY.has(tf);
  const comparing = cmpIds.length > 0 || cmpPeriod !== "none";
  const otherPeriod = cmpPeriod === "prev" ? previousOf(period) : cmpPeriod === "yoy" ? yearBefore(period) : null;

  useEffect(() => setBack(0), [id, tf, period.key, period.from, period.to]);

  // primary series
  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    const w = fetchWindow(tf, period, back);
    loadChart(id, tf, w.from, w.to)
      .then((r) => alive && setResp(r))
      .catch((e) => alive && (setError(String(e.message)), setResp(null)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [id, tf, period, back]);

  // comparison series (other instruments over the same period, or this instrument over another period)
  useEffect(() => {
    let alive = true;
    const jobs: Promise<[string, ChartBar[]]>[] = cmpIds.map((x) => {
      const w = fetchWindow(tf, period, 0);
      return loadChart(x, tf, w.from, w.to).then((r) => [x, r.bars] as [string, ChartBar[]]).catch(() => [x, []] as [string, ChartBar[]]);
    });
    if (otherPeriod) {
      const w = fetchWindow(tf, otherPeriod, 0);
      jobs.push(loadChart(id, tf, w.from, w.to).then((r) => ["__period", r.bars] as [string, ChartBar[]]).catch(() => ["__period", []] as [string, ChartBar[]]));
    }
    Promise.all(jobs).then((res) => alive && setExtra(Object.fromEntries(res)));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cmpIds.join(","), cmpPeriod, tf, period.from, period.to, id]);

  const bars = resp?.bars ?? [];
  const calc = useMemo(() => ({ t: bars.map((b) => b.time), c: bars.map((b) => b.close), h: bars.map((b) => b.high), l: bars.map((b) => b.low), v: bars.map((b) => b.volume) }), [bars]);
  const stats = useMemo(() => periodStats(bars, period, tf), [bars, period, tf]);
  const endIdx = useMemo(() => {
    let k = -1;
    bars.forEach((b, i) => b.time <= period.to && (k = i));
    return k;
  }, [bars, period.to]);
  const endInd = useMemo(() => {
    if (endIdx < 0) return null;
    const { c, h, l } = calc;
    const m = macd(c);
    return { rsi: rsi(c, 14)[endIdx], atr: atr(h, l, c, 14)[endIdx], macd: m.hist[endIdx], sma50: sma(c, 50)[endIdx], sma200: sma(c, 200)[endIdx], close: c[endIdx] };
  }, [calc, endIdx]);

  useEffect(() => {
    if (!mainRef.current || !bars.length) return;
    const tickFmt = (time: Time, type: TickMarkType) => {
      const d = new Date((time as number) * 1000);
      const o: Intl.DateTimeFormatOptions = { timeZone: tz };
      if (type === TickMarkType.Year) o.year = "numeric";
      else if (type === TickMarkType.Month) Object.assign(o, { month: "short", year: "2-digit" });
      else if (type === TickMarkType.DayOfMonth) Object.assign(o, { day: "numeric", month: "short" });
      else Object.assign(o, { hour: "2-digit", minute: "2-digit", hour12: false });
      return d.toLocaleString("fr-FR", o);
    };
    const opts = (h: number) => ({
      height: h,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#9aa7b8", fontSize: 11 },
      grid: { vertLines: { color: "rgba(255,255,255,0.04)" }, horzLines: { color: "rgba(255,255,255,0.04)" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "rgba(255,255,255,0.1)" },
      timeScale: { borderColor: "rgba(255,255,255,0.1)", timeVisible: intraday, secondsVisible: false, tickMarkFormatter: tickFmt, rightOffset: 4 },
      localization: { locale: "fr-FR", timeFormatter: (t: Time) => fmtStamp(t as number, intraday, tz) },
      autoSize: true,
    });
    const charts: IChartApi[] = [];
    const main = createChart(mainRef.current, opts(mainRef.current.clientWidth < 600 ? 320 : 440));
    mainChart.current = main;
    charts.push(main);
    const { t, c, h, l, v } = calc;
    let priceSeries: ISeriesApi<"Candlestick" | "Bar" | "Line">;

    if (comparing) {
      // % change from the first bar of the period; everything on one percent scale
      const base = (bs: ChartBar[], from: number, to: number, shift = 0) => {
        const inP = bs.filter((b) => b.time >= from && b.time <= to);
        if (!inP.length) return [];
        return inP.map((b) => ({ time: (b.time + shift) as UTCTimestamp, value: (b.close / inP[0].close - 1) * 100 }));
      };
      const pf = { priceFormat: { type: "custom" as const, formatter: (x: number) => `${x.toFixed(2)} %` } };
      priceSeries = main.addLineSeries({ color: CMP_COLORS[0], lineWidth: 2, title: id, ...pf });
      priceSeries.setData(base(bars, period.from, period.to));
      cmpIds.forEach((x, k) => main.addLineSeries({ color: CMP_COLORS[(k + 1) % CMP_COLORS.length], lineWidth: 1, title: x, ...pf }).setData(base(extra[x] ?? [], period.from, period.to)));
      if (otherPeriod && extra.__period) {
        main.addLineSeries({ color: "#e5e7eb", lineWidth: 1, lineStyle: LineStyle.Dashed, title: `${id} · ${otherPeriod.label}`, ...pf })
          .setData(base(extra.__period, otherPeriod.from, otherPeriod.to, period.from - otherPeriod.from));
      }
    } else {
      if (kind === "candles") {
        priceSeries = main.addCandlestickSeries({ upColor: "#2bb673", downColor: "#e5484d", borderVisible: false, wickUpColor: "#2bb673", wickDownColor: "#e5484d" });
        priceSeries.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
      } else if (kind === "ohlc") {
        priceSeries = main.addBarSeries({ upColor: "#2bb673", downColor: "#e5484d", thinBars: false });
        priceSeries.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
      } else {
        priceSeries = main.addLineSeries({ color: "#4c8dff", lineWidth: 2 });
        priceSeries.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, value: b.close })));
      }
      if (bars.some((b) => (b.volume ?? 0) > 0)) {
        const vs = main.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
        main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        vs.setData(bars.filter((b) => b.volume != null).map((b) => ({ time: b.time as UTCTimestamp, value: b.volume as number, color: b.close >= b.open ? "rgba(43,182,115,0.35)" : "rgba(229,72,77,0.35)" })));
      }
      const add = (name: string, vals: Num[], width: 1 | 2 = 1, style: LineStyle = LineStyle.Solid) =>
        main.addLineSeries({ color: COLORS[name], lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }).setData(line(t, vals));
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
      if (ov.has("VWAP") && intraday && v.some((x) => x)) add("VWAP", vwap(t, h, l, c, v), 2);
      if (plan) {
        const pl = (price: number | undefined, color: string, ttl: string) =>
          price != null && priceSeries.createPriceLine({ price, color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: ttl });
        pl(plan.entry, "#4c8dff", "ENTRÉE");
        pl(plan.stop, "#e5484d", "STOP-LOSS");
        pl(plan.target, "#2bb673", "TAKE-PROFIT");
      }
      // historical signal markers: archived opportunity detections for this instrument (daily+ only)
      const markers: SeriesMarker<Time>[] = [];
      if (!intraday) {
        const rows: Json[] = (track.data?.rows ?? []).filter((r: Json) => r.id === id && r.entry != null && r.profile === "swing");
        const seen = new Set<string>();
        for (const r of rows) {
          const tt = Math.floor(Date.parse(r.detected_at) / 1000);
          const bar = bars.find((b) => b.time >= tt - 86400 * 3 && b.time <= tt + 86400);
          if (!bar || seen.has(r.date)) continue;
          seen.add(r.date);
          const buy = r.direction === "Bullish";
          markers.push({ time: bar.time as UTCTimestamp, position: buy ? "belowBar" : "aboveBar", color: buy ? "#2bb673" : "#e5484d", shape: buy ? "arrowUp" : "arrowDown", text: `${buy ? "BUY" : "SELL"} ${r.outcome ?? ""}` });
        }
      }
      if (plan?.entry != null) markers.push({ time: bars[bars.length - 1].time as UTCTimestamp, position: "belowBar", color: "#4c8dff", shape: "circle", text: plan.label ?? "plan" });
      markers.sort((a, b) => (a.time as number) - (b.time as number));
      if (markers.length) priceSeries.setMarkers(markers);

      for (const p of PANES) {
        const el = paneRefs.current[p];
        if (!panes.has(p) || !el) continue;
        const ch = createChart(el, opts(120));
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
    }

    main.subscribeCrosshairMove((p) => {
      if (!p.time) return setHover(null);
      const k = bars.findIndex((b) => b.time === (p.time as number));
      setHover(k >= 0 ? { bar: bars[k], prev: bars[k - 1] } : null);
    });
    let syncing = false;
    for (const src of charts) {
      src.timeScale().subscribeVisibleLogicalRangeChange((r) => {
        if (syncing || !r) return;
        syncing = true;
        for (const dst of charts) if (dst !== src) dst.timeScale().setVisibleLogicalRange(r);
        syncing = false;
      });
    }
    // show exactly the selected period (clipped to the bars that really exist)
    const first = bars.findIndex((b) => b.time >= period.from);
    let last = -1;
    bars.forEach((b, i) => b.time <= period.to && (last = i));
    if (comparing) main.timeScale().fitContent();
    else if (first >= 0 && last >= first) main.timeScale().setVisibleLogicalRange({ from: first - 0.5, to: last + 3 });
    else main.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - 150), to: bars.length + 3 });
    return () => {
      mainChart.current = null;
      charts.forEach((ch) => ch.remove());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, calc, ov, panes, plan, period, tf, kind, comparing, extra, tz, track.data]);

  // range selection on the chart: two clicks define a new custom period
  useEffect(() => {
    const ch = mainChart.current;
    if (!ch || selecting === false) return;
    const h = (p: { time?: Time }) => {
      if (!p.time) return;
      const t0 = p.time as number;
      if (selecting === null) setSelecting(t0);
      else {
        const [a, b] = [Math.min(selecting, t0), Math.max(selecting, t0)];
        setPeriod(customPeriod(isoDay(a), isoDay(b)));
        setSelecting(false);
      }
    };
    ch.subscribeClick(h);
    return () => ch.unsubscribeClick(h);
  }, [selecting, setPeriod, bars]);

  const pan = (dir: number) => {
    const ts = mainChart.current?.timeScale();
    const r = ts?.getVisibleLogicalRange();
    if (!ts || !r) return;
    const w = (r.to - r.from) * 0.5 * dir;
    ts.setVisibleLogicalRange({ from: r.from + w, to: r.to + w });
    if (dir < 0 && r.from + w < 5) setBack((b) => b + Math.max(period.to - period.from, 120 * TF_SEC[tf]));
  };
  const zoom = (f: number) => {
    const ts = mainChart.current?.timeScale();
    const r = ts?.getVisibleLogicalRange();
    if (!ts || !r) return;
    const mid = (r.from + r.to) / 2, half = Math.max(5, ((r.to - r.from) / 2) * f);
    ts.setVisibleLogicalRange({ from: mid - half, to: mid + half });
  };
  const toggle = (set: Set<string>, setter: (s: Set<string>) => void, k: string) => {
    const n = new Set(set);
    n.has(k) ? n.delete(k) : n.add(k);
    setter(n);
  };
  const shown = hover?.bar ?? (endIdx >= 0 ? bars[endIdx] : bars[bars.length - 1]);
  const prevBar = hover ? hover.prev : endIdx > 0 ? bars[endIdx - 1] : undefined;
  const firstAvail = resp?.first_available ?? resp?.first_bar;
  const hasVol = bars.some((b) => (b.volume ?? 0) > 0);
  const noBarsInPeriod = !loading && bars.length > 0 && !stats && !bars.some((b) => b.time >= period.from && b.time <= period.to);

  return (
    <div className="chartpro">
      <div className="toolbar">
        {title && <b className="chart-title">{title}</b>}
        <PeriodPicker compact />
        <div className="seg" role="group" aria-label="Unité de temps">{TFS.map((x) => <button key={x} className={x === tf ? "on" : ""} onClick={() => setTf(x)} title={TF_FR[x]}>{x}</button>)}</div>
        <div className="seg" role="group" aria-label="Type de graphique">
          {([["candles", "Chandeliers"], ["ohlc", "OHLC"], ["line", "Ligne"]] as const).map(([k, l]) => <button key={k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}</button>)}
        </div>
      </div>
      <div className="toolbar">
        <div className="seg" role="group" aria-label="Navigation">
          <button onClick={() => pan(-1)} title="Reculer dans le temps">◀</button>
          <button onClick={() => pan(1)} title="Avancer dans le temps">▶</button>
          <button onClick={() => zoom(0.5)} title="Zoomer">＋</button>
          <button onClick={() => zoom(2)} title="Dézoomer">－</button>
          <button onClick={() => mainChart.current?.timeScale().scrollToRealTime()} title="Revenir à la période actuelle">⟲ Maintenant</button>
          <button onClick={() => setBack((b) => b + Math.max(period.to - period.from, 200 * TF_SEC[tf]))} title="Charger davantage d'historique">⇤ Plus d'historique</button>
          <button className={selecting !== false ? "on" : ""} onClick={() => setSelecting(selecting === false ? null : false)} title="Cliquer deux points du graphique pour définir la période">
            {selecting === false ? "⬚ Sélectionner une plage" : selecting === null ? "Cliquez le début…" : "Cliquez la fin…"}
          </button>
        </div>
        <div className="seg" role="group" aria-label="Indicateurs">{OVERLAYS.map((x) => <button key={x} className={ov.has(x) ? "on" : ""} disabled={comparing} onClick={() => toggle(ov, setOv, x)}>{x}</button>)}</div>
        <div className="seg" role="group" aria-label="Oscillateurs">{PANES.map((x) => <button key={x} className={panes.has(x) ? "on" : ""} disabled={comparing} onClick={() => toggle(panes, setPanes, x)}>{x}</button>)}</div>
      </div>
      <div className="toolbar">
        <span className="small muted">Comparer :</span>
        <select value={cmpAdd} onChange={(e) => { const x = e.target.value; setCmpAdd(""); if (x && x !== id && !cmpIds.includes(x) && cmpIds.length < 4) setCmpIds([...cmpIds, x]); }} aria-label="Ajouter un instrument à comparer">
          <option value="">+ instrument…</option>
          {universe.filter((u) => u.id !== id).map((u) => <option key={u.id} value={u.id}>{u.name} ({u.id})</option>)}
        </select>
        {cmpIds.map((x, k) => <button key={x} className="chip" style={{ borderColor: CMP_COLORS[(k + 1) % CMP_COLORS.length] }} onClick={() => setCmpIds(cmpIds.filter((y) => y !== x))}>{x} ✕</button>)}
        <select value={cmpPeriod} onChange={(e) => setCmpPeriod(e.target.value as typeof cmpPeriod)} aria-label="Comparer avec une autre période">
          <option value="none">période : aucune</option>
          <option value="prev">avec la période précédente</option>
          <option value="yoy">avec la même période un an plus tôt</option>
        </select>
        {comparing && <span className="small muted">Mode comparaison : variation en % depuis le début de la période (indicateurs masqués).</span>}
      </div>

      <div className="ohlc">
        {shown ? <>
          <b>{id}</b>
          <span className="stamp">{fmtStamp(shown.time, intraday, tz)}</span>
          <span>O {px(shown.open)}</span> <span>H {px(shown.high)}</span> <span>B {px(shown.low)}</span> <span>C {px(shown.close)}</span>
          {hasVol && shown.volume != null && <span>V {num(shown.volume, 0)}</span>}
          {prevBar && <span className={shown.close >= prevBar.close ? "pos" : "neg"}>{pct(shown.close / prevBar.close - 1)}</span>}
        </> : <span className="muted">{loading ? "chargement…" : "aucune donnée"}</span>}
        <span className="grow" />
        {resp && <span className={`badge ${resp.fallback ? "warn" : "muted"}`} title={(resp.errors ?? []).join(" | ")}>{resp.fallback ? "secours : " : ""}{resp.provider.replace("stored daily bars", "barres journalières stockées").replace("daily bars aggregated from hourly, UTC days", "barres journalières agrégées depuis l'horaire, jours UTC").replace(", fetched", ", récupérées le")} · {resp.delay.replace("delayed (unofficial, delay not stated)", "différé (non officiel, délai non précisé)").replace(/delayed ~(\d+) min \(unofficial\)/, "différé ~$1 min (non officiel)").replace("end of day (cached)", "fin de journée (copie)")}</span>}
      </div>
      <div className="periodline small">
        <span>Période : <b>{describe(period)}</b> (UTC)</span>
        {bars.length > 0 && <span>Chargé : {fmtStamp(bars[0].time, false)} → {fmtStamp(bars[bars.length - 1].time, intraday, tz)}</span>}
        {firstAvail && <span>{resp?.fallback ? "Première date de la copie stockée" : "Première date disponible chez le fournisseur"} : <b>{fmtStamp(Date.parse(firstAvail) / 1000, false)}</b></span>}
        {resp?.history_limit_days && <span className="warn">Historique {tf} limité aux {resp.history_limit_days} derniers jours</span>}
        {resp?.note && <span className="warn">{resp.note === "stored copy holds only the most recent ~3 years" ? "copie de secours : ~3 dernières années seulement" : resp.note.startsWith("Yahoo publishes no usable daily series") ? "Yahoo ne publie pas de série journalière exploitable pour ce symbole : barres journalières agrégées depuis ses barres horaires (730 derniers jours)" : resp.note.replace(/history is limited to the last (\d+) days by the provider; earlier part of the period has no (\S+) data/, "historique limité par le fournisseur aux $1 derniers jours ; la partie antérieure de la période n'a pas de données $2")}</span>}
      </div>
      {error && <div className="error">Données indisponibles pour {id} en {TF_FR[tf]} : {error}. Les unités intrajournalières dépendent de la source en direct ; jour et plus utilisent les barres stockées en secours.</div>}
      {noBarsInPeriod && <div className="note">Aucune barre réelle pour {id} en {TF_FR[tf]} dans cette période (marché fermé ou antérieure à l'historique du fournisseur). Rien n'est interpolé.</div>}
      {selecting !== false && <div className="note">Sélection de plage : cliquez sur le graphique au début puis à la fin de la période voulue.</div>}
      <div ref={mainRef} className="chart" />
      {!comparing && PANES.filter((p) => panes.has(p)).map((p) => (
        <div key={p}>
          <div className="pane-label">{p}{p === "RSI" ? " (14)" : p === "MACD" ? " (12,26,9)" : " (14)"}</div>
          <div ref={(el) => (paneRefs.current[p] = el)} className="chart" />
        </div>
      ))}
      {stats && (
        <div className="pstats">
          <div><span>Variation sur la période</span><b className={stats.chg >= 0 ? "pos" : "neg"}>{pct(stats.chg)}</b></div>
          <div><span>Plus haut</span><b>{px(stats.hi.high)}</b><em>{fmtStamp(stats.hi.time, intraday, tz)}</em></div>
          <div><span>Plus bas</span><b>{px(stats.lo.low)}</b><em>{fmtStamp(stats.lo.time, intraday, tz)}</em></div>
          <div><span>Volatilité annualisée</span><b>{pct(stats.vol, 1)}</b></div>
          <div><span>Drawdown max. (clôtures)</span><b className="neg">{pct(stats.mdd, 1)}</b></div>
          <div><span>Barres · % haussières</span><b>{stats.n} · {pct(stats.upShare, 0)}</b></div>
          {endInd && <>
            <div><span>RSI 14 en fin de période</span><b>{num(endInd.rsi, 1)}</b></div>
            <div><span>ATR 14 en fin de période</span><b>{px(endInd.atr)}</b></div>
            <div><span>MACD histo. fin de période</span><b className={(endInd.macd ?? 0) >= 0 ? "pos" : "neg"}>{num(endInd.macd, 5)}</b></div>
            <div><span>Prix vs SMA50 / SMA200</span><b>{endInd.sma50 == null ? "—" : endInd.close >= endInd.sma50 ? "au-dessus" : "en dessous"} / {endInd.sma200 == null ? "—" : endInd.close >= endInd.sma200 ? "au-dessus" : "en dessous"}</b></div>
          </>}
        </div>
      )}
      <p className="small muted">Barres réelles du fournisseur ; les trous (week-ends, jours fériés, cotations manquantes) restent des trous. Les indicateurs sont calculés sur l'historique chargé (période + préchauffage) et lus à la fin de la période. Lignes ENTRÉE / STOP-LOSS / TAKE-PROFIT et flèches BUY/SELL : plans théoriques du moteur d'opportunités, pas des ordres.</p>
    </div>
  );
}
