// Main header (rendered once by the layout): brand, market sessions, clock, data-provider status,
// notifications and settings. Pages never repeat these elements.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Json } from "./api";
import { ago, useData } from "./mdata";
import { sessions } from "./sessions";
import { ALERT_KINDS, tzOf, useStore } from "./store";

const SEV_RANK = { info: 0, warning: 1, critical: 2 } as const;

function useClock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 15_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

function Pop({ label, children, badge, tone }: { label: React.ReactNode; children: React.ReactNode; badge?: number; tone?: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="hpop" ref={ref}>
      <button className={`hbtn ${tone ?? ""}`} onClick={() => setOpen(!open)} aria-expanded={open}>{label}{badge ? <span className="hbadge">{badge}</span> : null}</button>
      {open && <div className="hpop-body">{children}</div>}
    </div>
  );
}

export function useAlerts() {
  const { settings } = useStore();
  const { data } = useData<Json>("alerts.json", 300_000);
  const list: Json[] = useMemo(() => (data?.alerts ?? []).filter((a: Json) => {
    const kind = a.kind === "event" ? "event" : a.kind;
    if (settings.notify.kinds[kind] === false) return false;
    if (SEV_RANK[a.severity as keyof typeof SEV_RANK] < SEV_RANK[settings.notify.minSeverity]) return false;
    if (settings.notify.watchlist.length && a.instruments?.length && !a.instruments.some((i: string) => settings.notify.watchlist.includes(i))) return false;
    return true;
  }), [data, settings.notify]);
  return { list, updated: data?.updated as string | undefined };
}

export function Header({ onMenu }: { onMenu: () => void }) {
  const now = useClock();
  const { settings, update } = useStore();
  const tz = tzOf(settings);
  const ss = useMemo(() => sessions(now), [now]);
  const status = useData<Json>("status.json", 300_000);
  const newsIdx = useData<Json>("news/index.json", 600_000);
  const cal = useData<Json>("calendar/events.json", 1_800_000);
  const { list: alerts } = useAlerts();
  const unseen = settings.notify.inApp ? alerts.filter((a) => a.at > settings.lastSeenAlert).length : 0;

  const scanAge = status.data?.as_of ? (Date.now() - Date.parse(status.data.as_of)) / 3600_000 : null;
  const prov: Record<string, number> = {};
  for (const p of status.data?.providers ?? []) prov[p.used ?? "aucune donnée"] = (prov[p.used ?? "aucune donnée"] ?? 0) + 1;
  const feeds: Json[] = newsIdx.data?.feeds ?? [];
  const feedsOk = feeds.filter((f) => f.ok).length;
  const tone = (ok: boolean | null, warn = false) => (ok == null ? "muted" : ok ? (warn ? "warn" : "pos") : "neg");
  const marketTone = tone(scanAge == null ? null : scanAge < 30, scanAge != null && scanAge > 3);
  const openCount = ss.filter((s) => s.open && s.id !== "crypto").length;

  return (
    <header className="topbar">
      <button className="burger" onClick={onMenu} aria-label="Ouvrir le menu">☰</button>
      <Link to="/" className="brand"><span className="logo">◆</span> <span className="hide-xs">QuantForge</span> <span className="muted small hide-sm">Terminal multi-actifs</span></Link>
      <span className="grow" />
      <Pop label={<><span className={`dot ${openCount ? "pos" : "muted"}`} /><span className="hide-sm"> Marchés {openCount} ouverts</span><span className="show-sm">{openCount}</span></>}>
        <h4>État des marchés (séances régulières)</h4>
        <table className="mini"><tbody>{ss.map((s) => <tr key={s.id}><td><span className={`dot ${s.open ? "pos" : "muted"}`} /> {s.name}</td><td>{s.open ? "ouvert" : "fermé"}</td><td className="muted small">{s.detail}</td></tr>)}</tbody></table>
        <p className="small muted">Jours fériés et fermetures anticipées non modélisés.</p>
      </Pop>
      <Pop label={<><span className={`dot ${marketTone}`} /><span className="hide-sm"> Données</span><span className="show-sm">⛁</span></>}>
        <h4>Sources de données</h4>
        <table className="mini"><tbody>
          <tr><td><span className={`dot ${marketTone}`} /> Scan marchés</td><td>{status.data ? `${ago(status.data.as_of)} · ${Object.entries(prov).map(([k, v]) => `${k} ${v}`).join(", ")}` : status.error ?? "…"}</td></tr>
          <tr><td><span className={`dot ${tone(feeds.length ? feedsOk / feeds.length > 0.6 : null)}`} /> Actualités (archive)</td><td>{feeds.length ? `${feedsOk}/${feeds.length} flux OK · ${ago(newsIdx.data?.last_run)}` : "en attente du premier archivage"}</td></tr>
          <tr><td><span className={`dot ${tone(cal.data ? true : null)}`} /> Calendrier économique</td><td>{cal.data ? `${cal.data.events?.length ?? 0} événements · ${ago(cal.data.updated)}` : "en attente du premier archivage"}</td></tr>
          <tr><td><span className="dot warn" /> Graphiques</td><td>Yahoo Finance (non officiel, différé) à la demande</td></tr>
        </tbody></table>
        <p className="small muted">Aucune donnée n'est présentée comme temps réel. <Link to="/settings" className="link">Qualité détaillée →</Link></p>
      </Pop>
      <Pop label={<>🔔</>} badge={unseen} tone={unseen ? "warn" : ""}>
        <h4>Notifications {settings.notify.inApp ? "" : "(désactivées dans l'application)"}</h4>
        {alerts.length === 0 && <p className="muted small">Aucune alerte correspondant à vos filtres.</p>}
        <ul className="alerts">{alerts.slice(0, 25).map((a) => (
          <li key={a.key + a.at} className={a.severity}>
            <span className="small muted">{new Date(a.at).toLocaleString("fr-FR", { timeZone: tz, weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
            <b> {a.title}</b>{a.detail && <span className="small muted"> — {a.detail}</span>}
            {a.instruments?.length > 0 && <div className="small">{a.instruments.slice(0, 8).map((i: string) => <Link key={i} to={`/instrument/${i}`} className="chip">{i}</Link>)}</div>}
          </li>))}
        </ul>
        <div className="row"><button onClick={() => update((s) => ({ ...s, lastSeenAlert: new Date().toISOString() }))}>Tout marquer comme lu</button><Link to="/settings" className="link small">Filtrer ({ALERT_KINDS.length} types)</Link></div>
      </Pop>
      <span className="clock" title={`Fuseau affiché : ${tz}`}>
        {now.toLocaleString("fr-FR", { timeZone: tz, weekday: "short", day: "numeric", month: "short", year: "numeric" })} <b>{now.toLocaleTimeString("fr-FR", { timeZone: tz, hour: "2-digit", minute: "2-digit" })}</b>
        <span className="muted small hide-sm"> {tz === "UTC" ? "UTC" : `· UTC ${now.toISOString().slice(11, 16)}`}</span>
      </span>
      <Link to="/settings" className="hbtn" title="Profil et paramètres">⚙</Link>
    </header>
  );
}
