// Global, persisted UI state: the analysis period (shared by charts, ranking, news, reports) and
// user settings (notifications, display, risk limits, emergency stop). Persisted in this browser
// (localStorage, guarded: private modes may refuse storage - then settings last for the session).
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { preset, resolve, type Period } from "./period";

export interface Settings {
  tz: "local" | "UTC";
  notify: { inApp: boolean; minSeverity: "info" | "warning" | "critical"; kinds: Record<string, boolean>; watchlist: string[] };
  limits: { maxRiskPerTradePct: number; maxVar99Pct: number; maxPositions: number; maxCorrelation: number; dailyLossStopPct: number };
  killSwitch: boolean;
  lastSeenAlert: string;
}

export const ALERT_KINDS: [string, string][] = [
  ["opportunity", "Opportunité importante détectée"], ["direction_change", "Changement de direction d'un signal"], ["entry_zone", "Instrument dans sa zone d'entrée"],
  ["news", "Actualité majeure"], ["central_bank", "Décision / communication de banque centrale"], ["event", "Événement économique important imminent"],
  ["volatility", "Forte hausse de la volatilité"], ["risk_limit", "Limite de risque atteinte"], ["data_source", "Source de données indisponible"],
];

const DEFAULTS: Settings = {
  tz: "local",
  notify: { inApp: true, minSeverity: "info", kinds: Object.fromEntries(ALERT_KINDS.map(([k]) => [k, true])), watchlist: [] },
  limits: { maxRiskPerTradePct: 1, maxVar99Pct: 4, maxPositions: 10, maxCorrelation: 0.85, dailyLossStopPct: 3 },
  killSwitch: false,
  lastSeenAlert: "",
};

const load = <T,>(k: string, d: T): T => {
  try {
    const v = localStorage.getItem(k);
    return v ? { ...d, ...JSON.parse(v) } : d;
  } catch {
    return d;
  }
};
const save = (k: string, v: unknown) => {
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* storage refused: keep in memory */
  }
};

interface Ctx { period: Period; setPeriod: (p: Period) => void; settings: Settings; update: (f: (s: Settings) => Settings) => void }
const C = createContext<Ctx | null>(null);

export function StoreProvider({ children }: { children: ReactNode }) {
  const [period, setP] = useState<Period>(() => resolve(load<Period>("qf.period", preset("6m"))));
  const [settings, setS] = useState<Settings>(() => {
    const s = load<Settings>("qf.settings", DEFAULTS);
    return { ...DEFAULTS, ...s, notify: { ...DEFAULTS.notify, ...s.notify, kinds: { ...DEFAULTS.notify.kinds, ...s.notify?.kinds } }, limits: { ...DEFAULTS.limits, ...s.limits } };
  });
  useEffect(() => save("qf.period", period), [period]);
  useEffect(() => save("qf.settings", settings), [settings]);
  const v = useMemo(() => ({ period, setPeriod: (p: Period) => setP(p), settings, update: (f: (s: Settings) => Settings) => setS((s) => f(s)) }), [period, settings]);
  return <C.Provider value={v}>{children}</C.Provider>;
}

export function useStore() {
  const c = useContext(C);
  if (!c) throw new Error("StoreProvider missing");
  return c;
}

export const tzOf = (s: Settings) => (s.tz === "UTC" ? "UTC" : Intl.DateTimeFormat().resolvedOptions().timeZone);
