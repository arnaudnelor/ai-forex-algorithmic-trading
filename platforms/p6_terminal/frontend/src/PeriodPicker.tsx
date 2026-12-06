// Period selector: quick presets + exact day / ISO week / month / quarter / year / several years /
// free start-end range. Changing it updates every view that uses the global period.
import { useEffect, useRef, useState } from "react";
import { customPeriod, dayPeriod, describe, isoDay, monthPeriod, PRESETS, preset, quarterPeriod, weekPeriod, yearPeriod, yearsPeriod, type Period } from "./period";
import { useStore } from "./store";

const THIS_YEAR = new Date().getUTCFullYear();
const YEARS = Array.from({ length: 40 }, (_, i) => THIS_YEAR - i);

export function PeriodPicker({ compact = false, value, onChange }: { compact?: boolean; value?: Period; onChange?: (p: Period) => void }) {
  const st = useStore();
  const period = value ?? st.period;
  const set = onChange ?? st.setPeriod;
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"day" | "week" | "month" | "quarter" | "year" | "years" | "custom">("custom");
  const [a, setA] = useState(isoDay(period.from));
  const [b, setB] = useState(isoDay(Math.min(period.to, Date.now() / 1000)));
  const [wk, setWk] = useState("");
  const [mo, setMo] = useState(isoDay(period.from).slice(0, 7));
  const [y1, setY1] = useState(THIS_YEAR - 1);
  const [y2, setY2] = useState(THIS_YEAR);
  const [q, setQ] = useState(1);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const pick = (p: Period) => {
    set(p);
    setOpen(false);
  };
  const apply = () => {
    if (mode === "day") pick(dayPeriod(a));
    if (mode === "week" && /^\d{4}-W\d{2}$/.test(wk)) pick(weekPeriod(wk));
    if (mode === "month" && mo) pick(monthPeriod(mo));
    if (mode === "quarter") pick(quarterPeriod(y1, q));
    if (mode === "year") pick(yearPeriod(y1));
    if (mode === "years") pick(yearsPeriod(y1, y2));
    if (mode === "custom" && a && b) pick(customPeriod(a, b));
  };
  return (
    <div className={`period ${compact ? "compact" : ""}`} ref={ref}>
      <button className="period-btn" onClick={() => setOpen(!open)} aria-expanded={open} title="Choisir la période analysée">
        <span className="cal">📅</span>
        <span><b>{period.label}</b>{!compact && <span className="muted small"> · {describe(period)} (UTC)</span>}</span>
        <span className="caret">▾</span>
      </button>
      {open && (
        <div className="period-pop" role="dialog" aria-label="Sélection de la période">
          <div className="period-presets">
            {PRESETS.map(([k, l]) => <button key={k} className={period.key === k ? "on" : ""} onClick={() => pick(preset(k))}>{l}</button>)}
          </div>
          <div className="period-exact">
            <div className="seg wrap">
              {([["day", "Jour précis"], ["week", "Semaine"], ["month", "Mois"], ["quarter", "Trimestre"], ["year", "Année"], ["years", "Plusieurs années"], ["custom", "Période personnalisée"]] as const).map(([k, l]) =>
                <button key={k} className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}
            </div>
            <div className="period-inputs">
              {mode === "day" && <label>Date <input type="date" value={a} onChange={(e) => setA(e.target.value)} /></label>}
              {mode === "week" && <label>Semaine (lundi → dimanche) <input type="week" value={wk} onChange={(e) => setWk(e.target.value)} placeholder="2025-W10" /></label>}
              {mode === "month" && <label>Mois <input type="month" value={mo} onChange={(e) => setMo(e.target.value)} /></label>}
              {mode === "quarter" && <>
                <label>Année <select value={y1} onChange={(e) => setY1(+e.target.value)}>{YEARS.map((y) => <option key={y}>{y}</option>)}</select></label>
                <label>Trimestre <select value={q} onChange={(e) => setQ(+e.target.value)}>{[1, 2, 3, 4].map((x) => <option key={x} value={x}>T{x}</option>)}</select></label>
              </>}
              {mode === "year" && <label>Année <select value={y1} onChange={(e) => setY1(+e.target.value)}>{YEARS.map((y) => <option key={y}>{y}</option>)}</select></label>}
              {mode === "years" && <>
                <label>De <select value={y1} onChange={(e) => setY1(+e.target.value)}>{YEARS.map((y) => <option key={y}>{y}</option>)}</select></label>
                <label>À <select value={y2} onChange={(e) => setY2(+e.target.value)}>{YEARS.map((y) => <option key={y}>{y}</option>)}</select></label>
              </>}
              {mode === "custom" && <>
                <label>Du <input type="date" value={a} onChange={(e) => setA(e.target.value)} /></label>
                <label>Au <input type="date" value={b} onChange={(e) => setB(e.target.value)} /></label>
              </>}
              <button className="primary" onClick={apply}>Appliquer</button>
            </div>
            <p className="small muted">Dates en UTC, bornes incluses. Une période sans données chez le fournisseur reste vide : rien n'est extrapolé.</p>
          </div>
        </div>
      )}
    </div>
  );
}
