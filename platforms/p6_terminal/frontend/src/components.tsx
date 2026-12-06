import { useEffect, useRef, useState, type ReactNode } from "react";
import { createChart, ColorType, type IChartApi, type UTCTimestamp } from "lightweight-charts";
import { api, type Json } from "./api";

export function usePoll<T>(path: string, ms = 5000): { data: T | null; error: string | null; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .get<T>(path)
        .then((d) => alive && (setData(d), setError(null)))
        .catch((e) => alive && setError(String(e.message ?? e)));
    load();
    const id = setInterval(load, ms);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [path, ms, tick]);
  return { data, error, reload: () => setTick((x) => x + 1) };
}

export const fmt = {
  num: (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }) : "—"),
  pct: (v: unknown, d = 2) => (typeof v === "number" && isFinite(v) ? `${(v * 100).toFixed(d)}%` : "—"),
  px: (v: unknown) => (typeof v === "number" ? (v > 20 ? v.toFixed(3) : v.toFixed(5)) : "—"),
  ts: (v: unknown) => (v ? String(v).replace("T", " ").slice(0, 19) : "—"),
};

export function Card({ title, children, right, wide }: { title: ReactNode; children: ReactNode; right?: ReactNode; wide?: boolean }) {
  return (
    <section className={`card${wide ? " wide" : ""}`}>
      <header>
        <h2>{title}</h2>
        {right}
      </header>
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "pos" | "neg" | "warn" | "muted" }) {
  return (
    <div className="stat">
      <span className="stat-label">{label}</span>
      <span className={`stat-value ${tone ?? ""}`}>{value}</span>
    </div>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
  return <span className={`badge ${tone ?? ""}`}>{children}</span>;
}

export function toneFor(v: string | undefined | null): string {
  if (!v) return "";
  if (["BUY", "STRONG", "OK", "NORMAL", "CANDIDATE_FOR_PAPER_TRADING", "take_profit", "FILLED", "RECOVERED"].includes(v)) return "pos";
  if (["SELL", "REJECT", "HALTED", "ERROR", "TAMPERED", "CRITICAL", "stop_loss", "REJECTED", "DISCONNECTED"].includes(v)) return "neg";
  if (["MODERATE", "INCONCLUSIVE", "ENTRIES_BLOCKED", "WARNING", "WEAK", "BLOCKED"].includes(v)) return "warn";
  return "muted";
}

export function Table({ rows, cols, empty = "Aucune donnée", max = 200 }: { rows: Json[]; cols: { key: string; label: string; render?: (r: Json) => ReactNode }[]; empty?: string; max?: number }) {
  if (!rows || rows.length === 0) return <p className="empty">{empty}</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>{cols.map((c) => <th key={c.key}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i}>{cols.map((c) => <td key={c.key}>{c.render ? c.render(r) : String(r[c.key] ?? "—")}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const CHART_OPTS = {
  layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#9aa7b8", fontSize: 11 },
  grid: { vertLines: { color: "rgba(255,255,255,0.04)" }, horzLines: { color: "rgba(255,255,255,0.04)" } },
  rightPriceScale: { borderColor: "rgba(255,255,255,0.1)" },
  timeScale: { borderColor: "rgba(255,255,255,0.1)" },
  autoSize: true,
};

export function CandleChart({ bars, height = 320 }: { bars: Json[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || !bars?.length) return;
    const chart: IChartApi = createChart(ref.current, { ...CHART_OPTS, height });
    const s = chart.addCandlestickSeries({ upColor: "#2bb673", downColor: "#e5484d", borderVisible: false, wickUpColor: "#2bb673", wickDownColor: "#e5484d" });
    s.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars, height]);
  return <div ref={ref} className="chart" style={{ height }} />;
}

export function LineChart({ points, height = 260, color = "#4c8dff" }: { points: { time: number; value: number }[]; height?: number; color?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || !points?.length) return;
    const chart = createChart(ref.current, { ...CHART_OPTS, height });
    const s = chart.addAreaSeries({ lineColor: color, topColor: `${color}55`, bottomColor: `${color}05`, lineWidth: 2 });
    s.setData(points.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points, height, color]);
  return <div ref={ref} className="chart" style={{ height }} />;
}

export function Bars({ data, unit = "" }: { data: Record<string, number>; unit?: string }) {
  const entries = Object.entries(data ?? {});
  if (!entries.length) return <p className="empty">Aucune donnée</p>;
  const max = Math.max(...entries.map(([, v]) => Math.abs(v))) || 1;
  return (
    <div className="hbars">
      {entries.map(([k, v]) => (
        <div className="hbar" key={k}>
          <span className="hbar-label">{k}</span>
          <div className="hbar-track">
            <div className={`hbar-fill ${v >= 0 ? "pos" : "neg"}`} style={{ width: `${(Math.abs(v) / max) * 100}%` }} />
          </div>
          <span className={`hbar-val ${v >= 0 ? "pos" : "neg"}`}>
            {fmt.num(v)}
            {unit}
          </span>
        </div>
      ))}
    </div>
  );
}

export function Heatmap({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  if (!labels?.length) return <p className="empty">Aucune donnée</p>;
  const color = (v: number) => {
    const a = Math.min(1, Math.abs(v));
    return v >= 0 ? `rgba(76,141,255,${a * 0.85})` : `rgba(229,72,77,${a * 0.85})`;
  };
  return (
    <div className="table-wrap">
      <table className="heat">
        <thead>
          <tr>
            <th />
            {labels.map((l) => <th key={l}>{l}</th>)}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, i) => (
            <tr key={labels[i]}>
              <th>{labels[i]}</th>
              {row.map((v, j) => (
                <td key={j} style={{ background: color(v) }}>
                  {v.toFixed(2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <div className="error">API error: {error}</div> : null;
}

/** Download rows as CSV (UTF-8 with BOM so Excel opens accents correctly). */
export function downloadCsv(name: string, rows: Json[], cols?: string[]) {
  if (!rows.length) return;
  const keys = cols ?? Object.keys(rows[0]);
  const esc = (v: unknown) => {
    const x = v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
    return /[",;\n]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x;
  };
  const body = [keys.join(";"), ...rows.map((r) => keys.map((k) => esc(r[k])).join(";"))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function Tabs({ value, onChange, items }: { value: string; onChange: (v: string) => void; items: [string, string][] }) {
  return <div className="tabs" role="tablist">{items.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{l}</button>)}</div>;
}
