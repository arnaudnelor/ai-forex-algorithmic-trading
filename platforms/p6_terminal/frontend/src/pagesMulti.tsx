// Multi-asset dashboards. Every number comes from the scan snapshots (data/market), the provider
// chart API or the research exports, and is labelled historical / backtested / hypothetical /
// theoretical / simulated. The header and the side menu are rendered once by the layout: pages
// never repeat them.
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ChartPro } from "./ChartPro";
import type { Json } from "./api";
import { Badge, Bars, Card, downloadCsv, ErrorNote, Heatmap, LineChart, Stat, Table, Tabs } from "./components";
import { ago, dirLabel, dirTone, GROUP_FR, GROUPS, loadData, num, pct, PROFILE_FR, PROFILES, px, side, useData, useJson } from "./mdata";
import { describe, fmtDay, isoDay, type Period } from "./period";
import { PeriodPicker } from "./PeriodPicker";
import { useStore } from "./store";
import { fr, frList, regimeFr } from "./tr";

type Snap = Json;
const useLatest = () => useData<Snap>("latest.json", 120_000);

/** Snapshot in force at the end of the selected period (archived rankings are never overwritten). */
export function useSnapshotAt(p: Period) {
  const idx = useData<Json>("snapshots/index.json", 600_000);
  const dates: string[] = idx.data?.dates ?? [];
  const target = isoDay(Math.min(p.to, Date.now() / 1000));
  const pick = [...dates].reverse().find((d) => d <= target) ?? null;
  const isLatest = !pick || pick === dates[dates.length - 1];
  const snap = useData<Snap>(isLatest ? "latest.json" : `snapshots/${pick}.json`, 300_000);
  const before = dates.length > 0 && !pick;
  return { ...snap, asOf: pick, firstArchive: dates[0] ?? null, beforeArchive: before, isLatest };
}

function ProfilePicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <div className="seg" role="group" aria-label="Horizon">{PROFILES.map(([k, l]) => <button key={k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{l}</button>)}</div>;
}
function GroupFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Classe d'actifs"><option value="All">Tous les marchés</option>{GROUPS.map((g) => <option key={g} value={g}>{GROUP_FR[g]}</option>)}</select>;
}
const instCell = (r: Json) => <Link to={`/instrument/${r.id}`} className="link">{r.name ?? r.id}<span className="muted small"> {r.id}</span></Link>;
const relTone = (r: string) => (r === "High" ? "pos" : r === "Medium" ? "warn" : "neg");
const REL_FR: Record<string, string> = { High: "Élevée", Medium: "Moyenne", Low: "Faible" };
const sideTone = (s: string) => (s === "BUY" ? "pos" : s === "SELL" ? "neg" : "muted");

function AsOfNote({ s }: { s: ReturnType<typeof useSnapshotAt> }) {
  if (s.beforeArchive) return <div className="note">Aucun classement archivé avant le {s.firstArchive} (début de l'archive). Choisissez une période plus récente.</div>;
  return <p className="small muted">Classement {s.isLatest ? <>le plus récent ({ago(s.data?.as_of)})</> : <>archivé au <b>{s.asOf}</b> (fin de la période choisie)</>} · scan du {s.data?.as_of?.replace("T", " ").slice(0, 16)} UTC.</p>;
}

/* ============================================================ 1. TABLEAU DE BORD GÉNÉRAL */
export function OverviewPage() {
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState("swing");
  const ca: Json[] = s?.class_attractiveness?.[prof] ?? [];
  const sum = s?.summaries?.daily ?? {};
  const byGroup = sum.by_group ?? {};
  const ch = s?.changes?.[prof] ?? {};
  const best = ca[0];
  const news = useJson<Json>("/api/news", 600_000);
  const top = (news.data?.clusters ?? []).filter((c: Json) => c.importance === "critical" || c.importance === "high").slice(0, 5);
  const cal = useJson<Json>("/api/calendar", 1_800_000);
  const nowIso = new Date().toISOString();
  const soon = (cal.data?.events ?? []).filter((e: Json) => e.impact === "high" && e.date >= nowIso).slice(0, 5);
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Où sont les opportunités ? (attractivité par marché)" wide right={<ProfilePicker value={prof} onChange={setProf} />}>
        {best && <p className="lead">Marché le plus attractif en <b>{PROFILE_FR[prof]}</b> actuellement : <b>{GROUP_FR[best.group]}</b> (score moyen du top 3 : {num(best.top_mean_score, 0)}).
          <span className="muted"> Les scores décrivent les conditions quantitatives actuelles, pas des rendements futurs.</span></p>}
        <div className="cards">
          {ca.map((c) => (
            <Link to={`/market/${c.group}`} key={c.group} className="mcard">
              <div className="mcard-h"><b>{GROUP_FR[c.group]}</b><span className="score">{num(c.top_mean_score, 0)}</span></div>
              <div className="bar"><div style={{ width: `${Math.min(100, c.top_mean_score)}%` }} /></div>
              <div className="small muted">{c.instruments} instruments · {pct(c.share_score_60plus, 0)} avec score ≥ 60</div>
              <div className="small"><span className="pos">▲ {pct(c.bullish_share, 0)}</span> <span className="neg">▼ {pct(c.bearish_share, 0)}</span>
                {byGroup[c.group] && <span className={(byGroup[c.group].avg_change ?? 0) >= 0 ? "pos" : "neg"}> · jour {pct(byGroup[c.group].avg_change)}</span>}</div>
              <div className="small muted">Leaders : {c.leaders.join(", ")}</div>
            </Link>
          ))}
        </div>
      </Card>
      <Card title="Plus fortes hausses (dernière séance)"><Table rows={(sum.top_gainers ?? []).filter((r: Json) => r.chg_1d > 0)} empty="Aucune hausse" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] }, { key: "chg_1d", label: "1 jour", render: (r) => <span className="pos">{pct(r.chg_1d)}</span> }]} /></Card>
      <Card title="Plus fortes baisses (dernière séance)"><Table rows={(sum.top_losers ?? []).filter((r: Json) => r.chg_1d < 0)} empty="Aucune baisse" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] }, { key: "chg_1d", label: "1 jour", render: (r) => <span className="neg">{pct(r.chg_1d)}</span> }]} /></Card>
      <Card title="Volatilité inhabituelle">
        <Table rows={sum.unusual_volatility ?? []} empty="Aucun mouvement anormal (|variation| < 2,5 σ et amplitude < 2 × ATR)" cols={[{ key: "id", label: "Instrument", render: instCell },
          { key: "move_z_1d", label: "Variation (σ)", render: (r) => num(r.move_z_1d, 1) }, { key: "tr_over_atr", label: "Amplitude / ATR", render: (r) => num(r.tr_over_atr, 1) }]} />
      </Card>
      <Card title="Momentum le plus fort (63 j, ajusté du risque)">
        <Table rows={sum.strongest_momentum ?? []} cols={[{ key: "id", label: "Instrument", render: instCell },
          { key: "mom_t_63", label: "t-stat", render: (r) => <span className={r.mom_t_63 >= 0 ? "pos" : "neg"}>{num(r.mom_t_63, 2)}</span> },
          { key: "direction", label: "Tendance", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> }]} />
      </Card>
      <Card title="À la une (importance élevée)" right={<Link to="/news" className="link small">Toutes les actualités →</Link>}>
        {news.error && <p className="error small">{news.error}</p>}
        {!news.data && !news.error && <p className="muted small">chargement…</p>}
        {news.data && !top.length && <p className="muted small">Aucune information d'importance élevée sur les 3 derniers jours.</p>}
        <ul className="plain">{top.map((c: Json) => <li key={c.key}><Badge tone={c.importance === "critical" ? "neg" : "warn"}>{c.importance === "critical" ? "critique" : "élevée"}</Badge> <a href={c.lead.link} target="_blank" rel="noreferrer" className="link">{c.lead.title}</a> <span className="small muted">{c.lead.source} · {ago(c.last_seen)}{c.confirmations > 1 ? ` · ${c.confirmations} sources` : ""}</span></li>)}</ul>
      </Card>
      <Card title="Événements majeurs à venir" right={<Link to="/news?tab=calendar" className="link small">Calendrier →</Link>}>
        {cal.data && !soon.length && <p className="muted small">Aucun événement à fort impact à venir dans le calendrier disponible (la source publie la semaine en cours).</p>}
        <ul className="plain">{soon.map((e: Json) => <li key={e.date + e.title}><b>{new Date(e.date).toLocaleString("fr-FR", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</b> {e.currency} — {e.title}{e.forecast ? <span className="small muted"> (prév. {e.forecast}, préc. {e.previous ?? "—"})</span> : null}</li>)}</ul>
      </Card>
      <Card title="Ce qui a changé depuis la séance archivée précédente">
        {ch.available ? <>
          <p className="small muted">vs {ch.previous_as_of?.slice(0, 10)} (classement {PROFILE_FR[prof]})</p>
          <p>Entrés dans le top 10 : {ch.entered_top?.length ? ch.entered_top.join(", ") : "—"} · Sortis : {ch.left_top?.length ? ch.left_top.join(", ") : "—"}</p>
          <Table rows={[...(ch.biggest_risers ?? []).slice(0, 5), ...(ch.biggest_fallers ?? []).slice(0, 5)]} cols={[{ key: "id", label: "Instrument" }, { key: "previous_rank", label: "Avant" }, { key: "rank", label: "Maintenant" },
            { key: "change", label: "Δ", render: (r) => <span className={r.change > 0 ? "pos" : "neg"}>{r.change > 0 ? "+" : ""}{r.change}</span> }]} />
        </> : <p className="muted">L'historique se constitue à partir du premier jour de scan (comparaison disponible dès le deuxième jour archivé).</p>}
      </Card>
      <Card title="Instruments à éviter actuellement" wide>
        <Table rows={s?.avoid ?? []} empty="Aucun instrument signalé" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] }, { key: "score", label: "Score", render: (r) => num(r.score, 0) },
          { key: "reasons", label: "Pourquoi", render: (r) => <span className="clip wrap">{frList(r.reasons).join(" · ")}</span> }]} />
      </Card>
    </div>
  );
}

/* ============================================================ 2. CLASSEMENT DES OPPORTUNITÉS */
export function RankingPage() {
  const { period } = useStore();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("view") ?? "ranking";
  const snap = useSnapshotAt(period);
  const s = snap.data;
  const hist = useData<Json>("rank_history.json", 600_000);
  const [prof, setProf] = useState("swing");
  const [grp, setGrp] = useState("All");
  const [sel, setSel] = useState<string | null>(null);
  const { settings } = useStore();
  const rows: Json[] = (s?.global_ranking?.[prof] ?? []).filter((r: Json) => grp === "All" || r.group === grp);
  const byId: Record<string, Json> = useMemo(() => Object.fromEntries((s?.instruments ?? []).map((i: Json) => [i.id, i])), [s]);
  const pastRank = (id: string, back: number) => {
    const days = Object.keys(hist.data?.days ?? {}).filter((d) => !snap.asOf || d <= snap.asOf).sort();
    const d = days[days.length - 1 - back];
    return d ? hist.data!.days[d]?.[prof]?.[id]?.[0] : undefined;
  };
  const inst = sel ? byId[sel] : null;
  const rk = inst?.ranking?.[prof];
  const bestBy: Record<string, Json | null> = s?.best_by_class?.[prof] ?? Object.fromEntries(GROUPS.map((g) => [g, (s?.global_ranking?.[prof] ?? []).find((r: Json) => r.group === g && r.direction !== 0) ?? null]));
  const o = s?.opportunities?.[prof];
  const items: Json[] = (o?.items ?? []).filter((x: Json) => grp === "All" || x.group === grp);
  const overall = (s?.global_ranking?.[prof] ?? []).find((r: Json) => r.direction !== 0);
  return (
    <div className="grid">
      <ErrorNote error={snap.error} />
      <Card title="Classement des opportunités" wide right={<span className="ctl"><PeriodPicker compact /><ProfilePicker value={prof} onChange={setProf} /><GroupFilter value={grp} onChange={setGrp} /></span>}>
        <Tabs value={tab} onChange={(v) => setSp({ view: v })} items={[["ranking", "Classement global"], ["best", "Meilleure opportunité par marché"], ["sheets", "Fiches d'opportunités"]]} />
        <AsOfNote s={snap} />
        {settings.killSwitch && <div className="error">Arrêt d'urgence actif (Paramètres) : les fiches restent consultables à titre d'analyse, aucune nouvelle proposition n'est mise en avant.</div>}
      </Card>

      {tab === "ranking" && <>
        {inst && rk && (
          <Card title={`${inst.name} — pourquoi rang n° ${rows.find((r) => r.id === inst.id)?.rank ?? "?"}`} wide right={<button className="link" onClick={() => setSel(null)}>fermer</button>}>
            <div className="two">
              <div>
                <p><Badge tone={dirTone(rk.direction)}>{dirLabel(rk.direction)}</Badge> score <b>{num(rk.score, 1)}</b> · fiabilité <b>{REL_FR[rk.reliability]}</b>{rk.reliability_reasons?.length ? ` (${frList(rk.reliability_reasons).join("; ")})` : ""}</p>
                <p className="pos">Points favorables : {frList(rk.why_high).join(", ") || "—"}</p>
                <p className="neg">Points défavorables : {frList(rk.why_low).join(", ") || "—"}</p>
                {rk.penalties?.length > 0 && <p className="small warn">Pénalités appliquées : {frList(rk.penalties).join(", ")}</p>}
                <p className="small muted">Performance historique des règles : {inst.history?.best_engine ? `${inst.history.best_engine}, n=${inst.history.n_trades}, espérance ${num(inst.history.expectancy_r, 2)} R (borne basse IC 95 % ${num(inst.history.expectancy_r_ci_low, 2)} R) — backtest, pas une prévision` : "non validée"}.</p>
                <Link className="link" to={`/instrument/${inst.id}`}>Analyse complète et graphique →</Link>
              </div>
              <div><Bars data={Object.fromEntries(Object.entries(rk.components).map(([k, v]) => [k, (v as number) * 100]))} /><p className="small muted">Composantes 0–100 (50 = neutre).</p></div>
            </div>
          </Card>
        )}
        <Card title={`Classement global — ${PROFILE_FR[prof]}`} wide right={<button onClick={() => downloadCsv(`classement_${prof}_${snap.asOf ?? "latest"}.csv`, rows)}>Exporter CSV</button>}>
          <p className="small muted">Score transparent 0–100 = pondération de momentum, tendance, force relative, conditions de volatilité, liquidité, coûts, risque/rendement, régime de marché et robustesse historique des règles, avec pénalités (sur-extension, données périmées, mouvement anormal, événement macro imminent). Le sentiment des actualités n'entre pas dans la direction. Poids : {Object.entries(s?.profiles?.[prof]?.weights ?? {}).filter(([, w]) => (w as number) > 0).map(([k, w]) => `${k} ${((w as number) * 100).toFixed(0)} %`).join(", ")}.</p>
          <Table rows={rows} max={150} cols={[
            { key: "rank", label: "#" }, { key: "id", label: "Instrument", render: (r) => <button className="link" onClick={() => { setSel(r.id); window.scrollTo({ top: 0, behavior: "smooth" }); }}>{r.name} <span className="muted small">{r.id}</span></button> },
            { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] }, { key: "direction", label: "Biais", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> },
            { key: "score", label: "Score", render: (r) => <span className="scorecell"><span style={{ width: `${r.score}%` }} />{num(r.score, 1)}</span> },
            { key: "reliability", label: "Fiabilité", render: (r) => <Badge tone={relTone(r.reliability)}>{REL_FR[r.reliability]}</Badge> },
            { key: "prev", label: "Rang il y a 1 / 5 / 21 séances", render: (r) => <span className="muted">{[1, 5, 21].map((b) => pastRank(r.id, b) ?? "—").join(" / ")}</span> },
            { key: "why", label: "Raisons principales", render: (r) => <span className="clip">{frList((byId[r.id]?.ranking?.[prof]?.why_high ?? [])).join(", ")}</span> },
          ]} />
        </Card>
      </>}

      {tab === "best" && <>
        <Card title={`Meilleure opportunité globale — ${PROFILE_FR[prof]}`} wide>
          {overall ? <p className="lead"><b>{overall.name}</b> ({GROUP_FR[overall.group]}) · <Badge tone={sideTone(side(overall.direction))}>{side(overall.direction)}</Badge> score <b>{num(overall.score, 1)}</b>, fiabilité {REL_FR[overall.reliability]} · <Link className="link" to={`/instrument/${overall.id}`}>analyse →</Link></p>
            : <div className="nothing">NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED</div>}
        </Card>
        {GROUPS.map((g) => {
          const b = bestBy[g];
          const i = b ? byId[b.id] : null;
          return (
            <Card key={g} title={`Meilleure opportunité ${GROUP_FR[g]}`}>
              {b && i ? <>
                <p><b>{b.name}</b> <Badge tone={sideTone(side(b.direction))}>{side(b.direction)}</Badge> score <b>{num(b.score, 1)}</b> · fiabilité {REL_FR[b.reliability]}</p>
                <p className="small pos">{frList(i.ranking[prof].why_high).join(", ")}</p>
                <p className="small neg">{frList(i.ranking[prof].why_low).join(", ") || "—"}</p>
                {b.score < 60 && <p className="small warn">Score inférieur à 60 : ne remplit pas les critères d'une fiche d'opportunité.</p>}
                <Link className="link small" to={`/instrument/${b.id}`}>Analyse →</Link>
              </> : <p className="muted">Aucun instrument avec une direction claire dans ce marché.</p>}
            </Card>
          );
        })}
      </>}

      {tab === "sheets" && <>
        <Card title={`Fiches d'opportunités — ${PROFILE_FR[prof]}`} wide>
          <p className="small muted">Critères : {o?.criteria ? fr(o.criteria) : "score ≥ 60, fiabilité moyenne/élevée, direction claire, risque/rendement ≥ 1,5"}. Les chiffres sont <b>historiques</b> (prix, volatilité), <b>issus de backtests</b> (statistiques des règles) ou <b>hypothétiques</b> (scénarios) — jamais des prévisions ni des promesses de rendement. Taille de position : 1 % de risque sur un compte de 100 000.</p>
          {!items.length && <div className="nothing">NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED<span>Aucun instrument ne remplit actuellement tous les critères{grp !== "All" ? ` en ${GROUP_FR[grp]}` : ""}. Mieux vaut ne rien proposer que fabriquer un signal.</span></div>}
        </Card>
        {items.map((x) => <PlanCard key={x.id} o={x} prof={prof} detectedAt={s?.as_of} />)}
      </>}
    </div>
  );
}

/* ============================================================ opportunity sheet */
export function PlanCard({ o, prof, detectedAt }: { o: Json; prof: string; detectedAt?: string }) {
  const p = o.plan;
  const sd = side(p.direction);
  const news = useJson<Json>("/api/news", 600_000);
  const related = (news.data?.clusters ?? []).filter((c: Json) => c.instruments.some((i: Json) => i.id === o.id)).slice(0, 3);
  const h = o.history;
  const conf = h?.n_trades ? (h.validated ? `IC 95 % de l'espérance > 0 (n=${h.n_trades})` : `IC 95 % de l'espérance inclut 0 (n=${h.n_trades})`) : "non mesurable (trop peu de signaux)";
  return (
    <Card title={<>{o.name} · {GROUP_FR[o.group]} · <Badge tone={sideTone(sd)}>{sd}</Badge></>} right={<span><Badge tone={sideTone(sd)}>score {num(o.score, 0)}</Badge></span>}>
      <div className="kv">
        <div><span>Détection</span><b>{detectedAt ? new Date(detectedAt).toLocaleString("fr-FR", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"}</b></div>
        <div><span>Horizon</span><b>{PROFILE_FR[prof]} · {fr(p.holding_period)}</b></div>
        <div><span>Prix actuel</span><b>{px(o.price ?? o.metrics?.price)}</b></div>
        <div><span>Zone d'entrée indicative</span><b>{px(p.entry_zone[0])} – {px(p.entry_zone[1])}</b></div>
        <div><span>Stop-loss théorique ({fr(p.stop_basis)})</span><b className="neg">{px(p.stop)}</b></div>
        <div><span>Objectif théorique ({fr(p.target_basis)})</span><b className="pos">{px(p.target)}</b></div>
        <div><span>Ratio risque / rendement</span><b>{num(p.risk_reward, 2)}</b></div>
        <div><span>Coûts estimés</span><b>{num(p.estimated_costs)} ({num(p.costs_in_R, 2)} R)</b></div>
        <div><span>Volatilité (20 j)</span><b>{pct(o.vol_20d ?? o.metrics?.vol_20d, 1)}</b></div>
        <div><span>Fiabilité des données</span><b>{REL_FR[o.reliability] ?? o.reliability}</b></div>
        <div><span>Confiance statistique (backtest)</span><b>{conf}</b></div>
      </div>
      <table className="scen">
        <thead><tr><th>Scénario (hypothétique)</th><th>P&L</th><th>% capital</th><th>Hypothèse</th></tr></thead>
        <tbody>{p.scenarios.map((x: Json) => <tr key={x.scenario}><td>{({ Conservative: "Prudent", "Base case": "Central", Optimistic: "Favorable" } as Record<string, string>)[x.scenario] ?? x.scenario}</td><td className={x.pnl >= 0 ? "pos" : "neg"}>{num(x.pnl)}</td><td>{num(x.pnl_pct_capital, 2)} %</td><td className="small">{fr(x.assumption)}</td></tr>)}</tbody>
      </table>
      <p className="small muted">{fr(p.assumptions)}.</p>
      {o.why && <p className="small"><b>Favorable :</b> {frList(o.why).join(", ")}</p>}
      {o.against?.length > 0 && <p className="small"><b>Défavorable :</b> {frList(o.against).join(", ")}</p>}
      {o.risks && <p className="small"><b>Risques principaux :</b> {frList(o.risks).join("; ")}</p>}
      <p className="small"><b>Invalidé si :</b> {frList(p.invalidation).join("; ")}</p>
      {h?.best_engine && <p className="small muted">Preuve backtestée : {h.best_engine} n={h.n_trades}, réussite {pct(h.win_rate, 0)}, espérance {num(h.expectancy_r, 2)} R ({h.window?.join(" → ")}). Performance passée des règles ≠ profit futur.</p>}
      <div className="small"><b>Actualités associées :</b> {related.length ? related.map((c: Json) => <div key={c.key}>· <a className="link" href={c.lead.link} target="_blank" rel="noreferrer">{c.lead.title}</a> <span className="muted">({c.lead.source}, {ago(c.last_seen)})</span></div>) : <span className="muted">aucune sur les 3 derniers jours</span>}</div>
    </Card>
  );
}

/* ============================================================ 3-8. TERMINAUX PAR MARCHÉ */
function usePeriodPerf(ids: string[], p: Period) {
  const [perf, setPerf] = useState<Record<string, { chg: number | null; note?: string }>>({});
  useEffect(() => {
    let alive = true;
    setPerf({});
    const one = (id: string) => loadData<Json>(`bars/D1/${id}.json`, 3_600_000).then((d) => {
      const b: number[][] = (d.bars ?? []).filter((r: number[]) => r[4] != null);
      const inP = b.filter((r) => r[0] >= p.from && r[0] <= p.to);
      if (inP.length < 2) return [id, { chg: null, note: b.length ? `historique stocké depuis ${isoDay(b[0][0])}` : "pas de barres" }] as const;
      return [id, { chg: inP[inP.length - 1][4] / inP[0][4] - 1 }] as const;
    }).catch(() => [id, { chg: null, note: "indisponible" }] as const);
    (async () => {
      // 6 requests at a time: polite to the data service, progressive display
      for (let k = 0; k < ids.length && alive; k += 6) {
        const part = await Promise.all(ids.slice(k, k + 6).map(one));
        if (alive) setPerf((cur) => ({ ...cur, ...Object.fromEntries(part) }));
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids.join(","), p.from, p.to]);
  return perf;
}

export function MarketPage() {
  const { group = "Forex" } = useParams();
  const { data: s, error } = useLatest();
  const { period } = useStore();
  const [prof, setProf] = useState(group === "Forex" ? "day" : "swing");
  const [sector, setSector] = useState("All");
  const all: Json[] = (s?.instruments ?? []).filter((i: Json) => i.group === group);
  const sectors = Array.from(new Set(all.map((i) => i.sector).filter(Boolean))) as string[];
  const rows = all.filter((i) => sector === "All" || i.sector === sector).sort((a, b) => b.ranking[prof].score - a.ranking[prof].score);
  const perf = usePeriodPerf(rows.map((r) => r.id), period);
  const isFut = group === "Futures" || group === "Commodities";
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title={`${GROUP_FR[group] ?? group} — ${rows.length} instruments`} wide right={<span className="ctl"><PeriodPicker compact /><ProfilePicker value={prof} onChange={setProf} />
        {sectors.length > 1 && <select value={sector} onChange={(e) => setSector(e.target.value)} aria-label="Secteur"><option value="All">Tous les secteurs</option>{sectors.map((x) => <option key={x}>{x}</option>)}</select>}</span>}>
        {group === "Forex" && <p className="small muted">Marché au comptant (spot) 24 h/24 du dimanche 17:00 au vendredi 17:00 (New York). Les profils scalping / intraday utilisent les barres horaires et le rapport coût / volatilité.</p>}
        {group === "Indices" && <p className="small muted">Indices au comptant : non négociables directement (passer par les futures correspondants — onglet Futures — des CFD ou des ETF). Ne pas confondre avec ces produits.</p>}
        {group === "Commodities" && <p className="small muted">Prix = contrat future le plus proche en continu (Yahoo « =F », non ajusté), pas un prix au comptant ni un ETF. Les jours de roll sont exclus des statistiques.</p>}
        {group === "Crypto" && <p className="small muted">Cryptomonnaies au comptant en USD, cotation 24 h/24, 7 j/7 (Yahoo, secours Binance).</p>}
        <Table rows={rows} max={200} empty="Aucune donnée pour ce marché (en attente du scan planifié)" cols={[
          { key: "id", label: "Instrument", render: instCell },
          ...(group === "Stocks" ? [{ key: "sector", label: "Secteur" }] : []),
          { key: "venue", label: "Cotation · horaires", render: (r: Json) => <span className="small muted">{fr(r.trading_hours) || "—"}{r.currency ? ` · ${r.currency}` : ""}</span> },
          { key: "price", label: "Prix", render: (r: Json) => px(r.metrics.price) },
          { key: "per", label: `Période (${period.label})`, render: (r: Json) => perf[r.id]?.chg != null ? <span className={perf[r.id].chg! >= 0 ? "pos" : "neg"}>{pct(perf[r.id].chg)}</span> : <span className="small muted" title={perf[r.id]?.note}>{perf[r.id] ? "n.d." : "…"}</span> },
          { key: "d", label: "1 j", render: (r: Json) => <span className={r.metrics.chg_1d >= 0 ? "pos" : "neg"}>{pct(r.metrics.chg_1d)}</span> },
          { key: "m", label: "1 mois", render: (r: Json) => <span className={r.metrics.chg_21d >= 0 ? "pos" : "neg"}>{pct(r.metrics.chg_21d)}</span> },
          { key: "vol", label: "Vol. 20 j", render: (r: Json) => pct(r.metrics.vol_20d, 1) },
          { key: "rsi", label: "RSI", render: (r: Json) => num(r.metrics.rsi14, 0) },
          { key: "atr", label: "ATR %", render: (r: Json) => pct(r.metrics.atr_pct, 2) },
          { key: "dd", label: "vs plus haut 52 sem.", render: (r: Json) => pct(r.metrics.drawdown_now, 1) },
          ...(group === "Stocks" ? [{ key: "liq", label: "Volume $ 20 j", render: (r: Json) => r.metrics.avg_dollar_volume_20d ? `${num(r.metrics.avg_dollar_volume_20d / 1e6, 0)} M` : "—" }] : []),
          ...(isFut ? [{ key: "fut", label: "Contrat / roll", render: (r: Json) => r.futures ? <span className={r.futures.in_roll_window ? "warn" : ""}>{r.futures.days_to_roll < 0 ? `${r.futures.recommended_active.code} (roulé)` : `${r.futures.front.code} · roll ${r.futures.days_to_roll} j`}</span> : "—" }] : []),
          { key: "regime", label: "Régime", render: (r: Json) => <span className="small">{regimeFr(r.metrics.regime)}</span> },
          { key: "dir", label: "Biais", render: (r: Json) => <Badge tone={dirTone(r.ranking[prof].direction)}>{dirLabel(r.ranking[prof].direction)}</Badge> },
          { key: "score", label: "Score", render: (r: Json) => <b>{num(r.ranking[prof].score, 0)}</b> },
          { key: "src", label: "Données", render: (r: Json) => <span className={`small ${r.data_status.stale ? "warn" : "muted"}`} title={r.data_status.delay}>{r.data_status.provider}{r.data_status.stale ? " (périmées)" : ""}</span> },
        ]} />
        <p className="small muted">Colonne « Période » : variation entre la première et la dernière clôture disponibles dans la période choisie ({describe(period)}), calculée sur les barres journalières stockées (~3 ans). « n.d. » = pas de données réelles dans la période.</p>
      </Card>
      {group === "Futures" && <FuturesCard s={s} />}
    </div>
  );
}

function FuturesCard({ s }: { s: Snap | null }) {
  const fut = (s?.instruments ?? []).filter((i: Json) => i.futures);
  return (
    <Card title="Contrats, échéances et calendrier de roll" wide>
      <p className="small muted">{fut[0]?.futures?.methodology}</p>
      <Table rows={fut} cols={[
        { key: "id", label: "Racine", render: (r) => <b>{r.futures.root}</b> }, { key: "name", label: "Contrat" }, { key: "ex", label: "Bourse", render: (r) => r.futures.exchange },
        { key: "mult", label: "Taille", render: (r) => r.futures.multiplier }, { key: "tick", label: "Tick", render: (r) => r.futures.tick },
        { key: "months", label: "Cycle", render: (r) => r.futures.listing_months },
        { key: "front", label: "Échéance proche", render: (r) => r.futures.front.code }, { key: "ltd", label: "Dernier jour (approx.)", render: (r) => r.futures.front.last_trade },
        { key: "roll", label: "Date de roll", render: (r) => r.futures.front.roll_date },
        { key: "dtr", label: "Jours avant roll", render: (r) => r.futures.days_to_roll < 0 ? <span className="warn">roll passé → {r.futures.recommended_active.code}</span> : <span className={r.futures.days_to_roll <= 5 ? "warn" : ""}>{r.futures.days_to_roll}</span> },
        { key: "act", label: "Contrat à utiliser", render: (r) => <b>{r.futures.recommended_active.code}</b> },
      ]} />
    </Card>
  );
}

/* ============================================================ fiche instrument */
export function InstrumentPage() {
  const { id = "" } = useParams();
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState("swing");
  const i: Json | undefined = (s?.instruments ?? []).find((x: Json) => x.id === id);
  const m = i?.metrics ?? {};
  const plan = i?.plans?.[prof];
  const news = useJson<Json>("/api/news", 600_000);
  const related = (news.data?.clusters ?? []).filter((c: Json) => c.instruments.some((x: Json) => x.id === id)).slice(0, 8);
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title={i ? `${i.name} (${i.id}) · ${GROUP_FR[i.group]}${i.sector ? " · " + i.sector : ""}` : id} wide right={<ProfilePicker value={prof} onChange={setProf} />}>
        <ChartPro id={id} plan={plan ? { entry: plan.entry, stop: plan.stop, target: plan.target, label: `${PROFILE_FR[prof]} ${side(plan.direction)}` } : null} />
      </Card>
      {i && <>
        <Card title="Profil quantitatif actuel (données historiques)">
          <div className="stats">
            <Stat label="Prix" value={px(m.price)} /><Stat label="1 jour" value={pct(m.chg_1d)} tone={m.chg_1d >= 0 ? "pos" : "neg"} />
            <Stat label="1 semaine" value={pct(m.chg_5d)} tone={m.chg_5d >= 0 ? "pos" : "neg"} /><Stat label="1 mois" value={pct(m.chg_21d)} tone={m.chg_21d >= 0 ? "pos" : "neg"} />
            <Stat label="Depuis le 1er janvier" value={pct(m.ytd)} /><Stat label="Vol. réalisée 20 j" value={pct(m.vol_20d, 1)} /><Stat label="Vol. historique 1 an" value={pct(m.vol_252d, 1)} />
            <Stat label="Percentile de vol." value={pct(m.vol_percentile, 0)} /><Stat label="ADX 14" value={num(m.adx14, 0)} />
            <Stat label="DD max. 1 an" value={pct(m.max_drawdown_252d, 1)} tone="neg" /><Stat label="Sharpe 1 an" value={num(m.sharpe_252d)} /><Stat label="Régime" value={<span className="small">{regimeFr(m.regime)}</span>} />
          </div>
          <p className="small muted">Source : {i.data_status.provider} · {i.data_status.delay} · dernière barre {i.data_status.last_bar} · qualité {num(i.data_status.quality_score, 2)}{i.data_status.close_only ? " · source clôture seule" : ""}. Horaires : {fr(i.trading_hours) || "—"}. Coût aller-retour estimé {i.cost_bps} pb (hypothèse).</p>
          {i.events?.length > 0 && <p className="small warn">Événements macro à fort impact dans la fenêtre : {i.events.map((e: Json) => `${e.currency} ${e.title} (dans ${e.hours_ahead} h)`).join("; ")}</p>}
        </Card>
        <Card title={`Explication du classement — ${PROFILE_FR[prof]}`}>
          <p><Badge tone={dirTone(i.ranking[prof].direction)}>{dirLabel(i.ranking[prof].direction)}</Badge> score <b>{num(i.ranking[prof].score, 1)}</b>, fiabilité <b>{REL_FR[i.ranking[prof].reliability]}</b></p>
          <p className="pos">Favorable : {frList(i.ranking[prof].why_high).join(", ") || "—"}</p>
          <p className="neg">Défavorable : {frList(i.ranking[prof].why_low).join(", ") || "—"}</p>
          <Bars data={Object.fromEntries(Object.entries(i.ranking[prof].components).map(([k, v]) => [k, (v as number) * 100]))} />
          <p className="small muted">Risques principaux : {frList(i.risks).join("; ")}</p>
        </Card>
        {plan && <PlanCard o={{ ...i, plan, score: i.ranking[prof].score, reliability: i.ranking[prof].reliability, why: i.ranking[prof].why_high, against: i.ranking[prof].why_low }} prof={prof} detectedAt={s?.as_of} />}
        <Card title="Actualités liées (3 derniers jours)" wide>
          {!related.length && <p className="muted small">{news.data ? "Aucune actualité reliée à cet instrument par les règles de correspondance." : "chargement…"}</p>}
          <ul className="plain">{related.map((c: Json) => <li key={c.key}><a className="link" href={c.lead.link} target="_blank" rel="noreferrer">{c.lead.title}</a> <span className="small muted">{c.lead.source} · {ago(c.last_seen)} · {c.instruments.find((x: Json) => x.id === id)?.why}</span></li>)}</ul>
        </Card>
      </>}
    </div>
  );
}

/* ============================================================ 9. GRAPHIQUES AVANCÉS */
export function ChartsPage() {
  const { data: s } = useLatest();
  const [id, setId] = useState(() => new URLSearchParams(location.search).get("id") ?? "EURUSD");
  const [q, setQ] = useState("");
  const list: Json[] = s?.instruments ?? [];
  const universe = list.length ? list : [{ id: "EURUSD", name: "EUR/USD", group: "Forex" }];
  const filtered = universe.filter((i) => !q || `${i.id} ${i.name}`.toLowerCase().includes(q.toLowerCase())).slice(0, 80);
  const inst = list.find((i) => i.id === id);
  return (
    <div className="grid">
      <Card title="Graphiques avancés" wide right={<span className="ctl">
        <input className="search" placeholder="Rechercher un instrument…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Rechercher un instrument" />
        <select value={id} onChange={(e) => setId(e.target.value)} aria-label="Instrument">{GROUPS.map((g) => <optgroup key={g} label={GROUP_FR[g]}>{filtered.filter((i) => i.group === g).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.id})</option>)}</optgroup>)}</select></span>}>
        <ChartPro key={id} id={id} plan={inst?.plans?.swing ? { entry: inst.plans.swing.entry, stop: inst.plans.swing.stop, target: inst.plans.swing.target, label: `swing ${side(inst.plans.swing.direction)}` } : null} />
      </Card>
    </div>
  );
}

/* ============================================================ 11. RECHERCHE QUANTITATIVE */
export function ResearchPage() {
  const { data, error } = useData<Json>("research.json", 3_600_000);
  const st: Json[] = data?.studies ?? [];
  const latest = useLatest();
  const engines: Json[] = (latest.data?.instruments ?? []).filter((i: Json) => i.history?.engines).map((i: Json) => ({ id: i.id, group: i.group, ...i.history }));
  const validated = engines.filter((e) => e.validated).length;
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Laboratoire : stratégies testées et validation" wide right={<span className="muted small">{data?.label}</span>}>
        <p className="small muted">Chaque stratégie passe : séparation in-sample / out-of-sample, walk-forward, coûts et slippage (×2 spread), Monte Carlo, contrôle du sur-ajustement (PBO, Deflated Sharpe). Une stratégie n'est jamais retenue sur la seule base de résultats optimisés.</p>
        <Table rows={st} cols={[
          { key: "strategy_id", label: "Stratégie" }, { key: "decision", label: "Décision", render: (r) => <Badge tone={r.decision === "REJECT" ? "neg" : r.decision?.startsWith("CANDIDATE") ? "pos" : "warn"}>{r.decision}</Badge> },
          { key: "is", label: "Sharpe IS", render: (r) => num(r.in_sample?.sharpe) }, { key: "oos", label: "Sharpe OOS", render: (r) => num(r.out_of_sample?.sharpe) },
          { key: "ret", label: "Rendement OOS", render: (r) => pct(r.out_of_sample?.total_return) }, { key: "dd", label: "DD max OOS", render: (r) => pct(r.out_of_sample?.max_drawdown) },
          { key: "n", label: "Trades OOS", render: (r) => r.out_of_sample?.n_trades ?? "—" }, { key: "wf", label: "Plis WF positifs", render: (r) => pct(r.walk_forward?.pct_positive_folds, 0) },
          { key: "pbo", label: "PBO", render: (r) => num(r.overfitting?.pbo) }, { key: "dsr", label: "DSR", render: (r) => num(r.overfitting?.dsr) },
          { key: "x2", label: "Sharpe à 2× spread", render: (r) => num(r.robustness?.spread_x2?.sharpe) },
        ]} empty="Pas encore d'export de recherche" />
      </Card>
      <Card title="Robustesse des règles par instrument (multi-actifs)" wide right={<button onClick={() => downloadCsv("robustesse_regles.csv", engines, ["id", "group", "best_engine", "n_trades", "win_rate", "expectancy_r", "expectancy_r_ci_low", "validated"])}>Exporter CSV</button>}>
        <p className="small muted">Moteurs de signaux rejoués sur les 80 % les plus anciens de l'historique de chaque instrument (hors échantillon récent). « Validée » = borne basse de l'IC 95 % de l'espérance &gt; 0. {validated}/{engines.length} instruments validés — les autres ne doivent pas être jugés performants.</p>
        <Table rows={engines} max={120} cols={[{ key: "id", label: "Instrument" }, { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] }, { key: "best_engine", label: "Meilleure règle" },
          { key: "n_trades", label: "n" }, { key: "win_rate", label: "Réussite", render: (r) => pct(r.win_rate, 0) }, { key: "expectancy_r", label: "Espérance (R)", render: (r) => num(r.expectancy_r, 2) },
          { key: "ci", label: "IC 95 % bas", render: (r) => <span className={r.expectancy_r_ci_low > 0 ? "pos" : "neg"}>{num(r.expectancy_r_ci_low, 2)}</span> },
          { key: "v", label: "Validée", render: (r) => <Badge tone={r.validated ? "pos" : "muted"}>{r.validated ? "oui" : "non"}</Badge> }, { key: "w", label: "Fenêtre", render: (r) => <span className="small muted">{r.window?.join(" → ")}</span> }]} />
      </Card>
      {st.filter((x) => x.spec).map((x) => (
        <Card key={x.strategy_id} title={x.spec.name}>
          <p className="small">{x.spec.hypothesis}</p>
          <p className="small muted">{(x.decision_reasons ?? []).slice(0, 6).join(" · ")}</p>
        </Card>
      ))}
    </div>
  );
}

/* ============================================================ 12. PORTEFEUILLE ET RISQUE */
export function RiskPage() {
  const { data: r, error } = useData<Json>("portfolio_risk.json", 600_000);
  const sim = useData<Json>("simulation.json", 3_600_000);
  const { data: s } = useLatest();
  const { settings, update } = useStore();
  const L = settings.limits;
  const cap = r?.capital ?? 100_000;
  const v = r?.var ?? {};
  const var99pct = v.hist_99 != null ? (100 * v.hist_99) / cap : null;
  const checks = r ? [
    { label: `VaR 99 % ≤ ${L.maxVar99Pct} % du capital`, ok: var99pct == null || var99pct <= L.maxVar99Pct, value: var99pct != null ? `${num(var99pct, 2)} %` : "—" },
    { label: `Positions ≤ ${L.maxPositions}`, ok: (r.positions?.length ?? 0) <= L.maxPositions, value: r.positions?.length ?? 0 },
    { label: `Risque par position ≤ ${L.maxRiskPerTradePct} %`, ok: (r.positions ?? []).every((p: Json) => p.risk_pct <= L.maxRiskPerTradePct), value: `${num(Math.max(0, ...(r.positions ?? []).map((p: Json) => p.risk_pct)), 2)} %` },
    { label: `Corrélation par paire ≤ ±${L.maxCorrelation}`, ok: (r.top_correlations ?? []).every((c: Json) => Math.abs(c.rho) <= L.maxCorrelation), value: r.top_correlations?.[0] ? `${r.top_correlations[0].a}/${r.top_correlations[0].b} ${num(r.top_correlations[0].rho, 2)}` : "—" },
  ] : [];
  const setL = (k: keyof typeof L, x: number) => update((st) => ({ ...st, limits: { ...st.limits, [k]: x } }));
  const perf = sim.data?.performance ?? {};
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Mode et arrêt d'urgence" wide>
        <div className="row">
          <Badge tone="warn">MODE SIMULATION (par défaut)</Badge><Badge tone="muted">Exécution réelle : désactivée</Badge>
          <label className="switch"><input type="checkbox" checked={settings.killSwitch} onChange={(e) => update((st) => ({ ...st, killSwitch: e.target.checked }))} /> Arrêt d'urgence {settings.killSwitch ? <b className="neg">ACTIVÉ</b> : "désactivé"}</label>
        </div>
        <p className="small muted">Aucune exécution réelle n'est possible depuis ce terminal : elle exigerait une autorisation explicite séparée et un courtier configuré. L'arrêt d'urgence suspend la mise en avant de nouvelles propositions dans l'interface (et, dans le moteur local, bloque tout nouvel ordre simulé).</p>
      </Card>
      <Card title="Portefeuille hypothétique : fiches swing actuelles à 1 % de risque" wide right={<span className="small muted">{r?.generated_at ? `calculé ${ago(r.generated_at)}` : ""}</span>}>
        <p className="small muted">{r?.label} Échantillon : {r?.sample ? `${r.sample.from} → ${r.sample.to} (${r.sample.days} séances)` : "—"}.</p>
        <div className="stats">
          <Stat label="Positions" value={r?.positions?.length ?? "—"} /><Stat label="Exposition brute" value={num(r?.gross_exposure, 0)} /><Stat label="Exposition nette" value={num(r?.net_exposure, 0)} />
          <Stat label="Volatilité quotidienne" value={r?.daily_vol_pct != null ? `${num(r.daily_vol_pct, 2)} %` : "—"} />
          <Stat label="VaR 95 % (hist.)" value={num(v.hist_95, 0)} /><Stat label="VaR 99 % (hist.)" value={num(v.hist_99, 0)} tone={var99pct != null && var99pct > L.maxVar99Pct ? "neg" : undefined} />
          <Stat label="CVaR 95 %" value={num(v.cvar_95, 0)} /><Stat label="CVaR 99 %" value={num(v.cvar_99, 0)} /><Stat label="VaR 99 % Monte Carlo" value={num(v.mc_99, 0)} /><Stat label="VaR 99 % paramétrique" value={num(v.param_99, 0)} />
        </div>
        <Table rows={r?.positions ?? []} empty="Aucune fiche swing actuellement — portefeuille vide" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Classe", render: (x) => GROUP_FR[x.group] },
          { key: "direction", label: "Sens", render: (x) => <Badge tone={sideTone(side(x.direction))}>{side(x.direction)}</Badge> }, { key: "notional", label: "Exposition", render: (x) => num(x.notional, 0) },
          { key: "risk_amount", label: "Risque (au stop)", render: (x) => num(x.risk_amount, 0) }, { key: "risk_pct", label: "% capital", render: (x) => `${num(x.risk_pct, 2)} %` }]} />
      </Card>
      <Card title="Exposition par classe d'actifs (% du capital)"><Bars data={r?.exposure_by_class_pct ?? {}} unit="%" /></Card>
      <Card title="Tests de résistance (P&L hypothétique)"><Bars data={r?.stress ?? {}} /><p className="small muted">Chocs instantanés appliqués aux expositions + pires périodes historiques de l'échantillon.</p></Card>
      <Card title="Limites de risque (configurables)" wide>
        <div className="limits">
          <label>Risque max. par transaction (%) <input type="number" step="0.1" min="0.1" value={L.maxRiskPerTradePct} onChange={(e) => setL("maxRiskPerTradePct", +e.target.value)} /></label>
          <label>VaR 99 % max. (% du capital) <input type="number" step="0.5" min="0.5" value={L.maxVar99Pct} onChange={(e) => setL("maxVar99Pct", +e.target.value)} /></label>
          <label>Nombre max. de positions <input type="number" min="1" value={L.maxPositions} onChange={(e) => setL("maxPositions", +e.target.value)} /></label>
          <label>Corrélation max. entre deux positions <input type="number" step="0.05" min="0" max="1" value={L.maxCorrelation} onChange={(e) => setL("maxCorrelation", +e.target.value)} /></label>
          <label>Perte quotidienne avant arrêt (%) <input type="number" step="0.5" min="0.5" value={L.dailyLossStopPct} onChange={(e) => setL("dailyLossStopPct", +e.target.value)} /></label>
        </div>
        <Table rows={checks} cols={[{ key: "label", label: "Contrôle" }, { key: "value", label: "Valeur actuelle" }, { key: "ok", label: "État", render: (x) => <Badge tone={x.ok ? "pos" : "neg"}>{x.ok ? "respectée" : "DÉPASSÉE"}</Badge> }]} />
        {(r?.breaches ?? []).length > 0 && <p className="small neg">Dépassements relevés par le moteur (limites serveur config/risk_limits.json) : {r!.breaches.join(" · ")}</p>}
        <p className="small muted">Vos limites sont enregistrées dans ce navigateur et évaluées ici ; les limites serveur déclenchent les alertes (et Telegram si configuré).</p>
      </Card>
      <Card title="Corrélations les plus fortes du portefeuille">
        <Table rows={r?.top_correlations ?? []} cols={[{ key: "a", label: "A" }, { key: "b", label: "B" }, { key: "rho", label: "ρ (quotidien)", render: (x) => <span className={Math.abs(x.rho) > L.maxCorrelation ? "neg" : ""}>{num(x.rho, 2)}</span> }]} />
      </Card>
      <Card title="Corrélation multi-marchés (60 jours, univers classé)" wide>
        {s?.correlation ? <Heatmap labels={s.correlation.ids.slice(0, 24)} matrix={s.correlation.matrix.slice(0, 24).map((row: (number | null)[]) => row.slice(0, 24).map((x) => x ?? 0))} /> : <p className="empty">Aucune donnée</p>}
      </Card>
      <Card title="Moteur local : rejeu simulé sur historique FX" wide right={<span className="small muted">{sim.data?.label}</span>}>
        <div className="stats"><Stat label="Rendement total" value={pct(perf.metrics?.total_return)} /><Stat label="Sharpe" value={num(perf.metrics?.sharpe)} /><Stat label="DD max." value={pct(perf.metrics?.max_drawdown)} tone="neg" /><Stat label="Trades" value={perf.metrics?.n_trades ?? "—"} /><Stat label="Réussite" value={pct(perf.metrics?.win_rate, 0)} /><Stat label="Profit factor" value={num(perf.metrics?.profit_factor)} /></div>
        <p className="small muted">Simulation sur données historiques ({perf.start} → {perf.end}) avec le moteur d'exécution simulé, risque inclus ; ce ne sont pas des résultats de trading réel.</p>
      </Card>
    </div>
  );
}

/* ============================================================ 13. HISTORIQUE, PERFORMANCES ET RAPPORTS */
const REPORTS: [string, string][] = [["daily", "Quotidien"], ["weekly", "Hebdomadaire"], ["monthly", "Mensuel"], ["quarterly", "Trimestriel"], ["annual", "Annuel"], ["custom", "Période choisie"]];

export function HistoryPage() {
  const { period, setPeriod } = useStore();
  const idx = useData<Json>("snapshots/index.json", 600_000);
  const hist = useData<Json>("rank_history.json", 600_000);
  const track = useData<Json>("track_record.json", 600_000);
  const { data: s } = useLatest();
  const [prof, setProf] = useState("swing");
  const [who, setWho] = useState("EURUSD");
  const [rep, setRep] = useState("custom");
  const [day, setDay] = useState("");
  const dates: string[] = idx.data?.dates ?? [];
  const inP = (d: string) => d >= isoDay(period.from) && d <= isoDay(Math.min(period.to, Date.now() / 1000));
  const pdays = dates.filter(inP);
  const [scans, setScans] = useState<Json[]>([]);
  useEffect(() => {
    let alive = true;
    Promise.all(pdays.slice(-62).map((d) => loadData<Json>(`scans/${d}.json`, 3_600_000).catch(() => null))).then((r) => alive && setScans(r.filter(Boolean) as Json[]));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pdays.join(",")]);
  const pickReport = (k: string) => {
    setRep(k);
    const now = new Date();
    const y = now.getUTCFullYear(), m = now.getUTCMonth();
    const P = (f: number, t: number, label: string): Period => ({ key: `report:${k}`, label, from: f / 1000, to: t / 1000 - 1 });
    if (k === "daily") setPeriod(P(Date.UTC(y, m, now.getUTCDate()), Date.UTC(y, m, now.getUTCDate() + 1), "rapport quotidien"));
    if (k === "weekly") { const d0 = Date.UTC(y, m, now.getUTCDate() - ((now.getUTCDay() + 6) % 7)); setPeriod(P(d0, d0 + 7 * 86400_000, "rapport hebdomadaire")); }
    if (k === "monthly") setPeriod(P(Date.UTC(y, m, 1), Date.UTC(y, m + 1, 1), "rapport mensuel"));
    if (k === "quarterly") { const q0 = Math.floor(m / 3) * 3; setPeriod(P(Date.UTC(y, q0, 1), Date.UTC(y, q0 + 3, 1), "rapport trimestriel")); }
    if (k === "annual") setPeriod(P(Date.UTC(y, 0, 1), Date.UTC(y + 1, 0, 1), "rapport annuel"));
  };
  const rows: Json[] = (track.data?.rows ?? []).filter((r: Json) => inP(r.date) && (r.profile === prof || prof === "all"));
  const plans = rows.filter((r) => r.entry != null);
  const closed = plans.filter((r) => ["stop", "target", "expired"].includes(r.outcome));
  const rs = closed.map((r) => r.r as number);
  const wins = rs.filter((x) => x > 0), losses = rs.filter((x) => x <= 0);
  let eq = 0, peak = 0, mdd = 0;
  for (const x of rs) { eq += x; peak = Math.max(peak, eq); mdd = Math.min(mdd, eq - peak); }
  const avg = (a: number[]) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
  // ranking aggregate over the period: average score and days in top 10
  const agg = useMemo(() => {
    const acc: Record<string, { id: string; days: number; top10: number; sum: number }> = {};
    for (const [d, v] of Object.entries(hist.data?.days ?? {})) {
      if (!inP(d)) continue;
      for (const [id, [rank, score]] of Object.entries((v as Json)[prof === "all" ? "swing" : prof] ?? {}) as [string, number[]][]) {
        const a = (acc[id] ??= { id, days: 0, top10: 0, sum: 0 });
        a.days++;
        a.sum += score;
        if (rank <= 10) a.top10++;
      }
    }
    return Object.values(acc).map((a) => ({ ...a, avg: a.sum / a.days })).sort((a, b) => b.avg - a.avg);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hist.data, period.from, period.to, prof]);
  const series = Object.entries(hist.data?.days ?? {}).filter(([d]) => inP(d)).sort().map(([d, v]) => ({ time: Date.parse(d) / 1000, value: (v as Json)[prof === "all" ? "swing" : prof]?.[who]?.[1] })).filter((p) => p.value != null);
  const past = useData<Json>(day ? `snapshots/${day}.json` : null, 3_600_000);
  const nScans = scans.reduce((a, x) => a + (x.scans?.length ?? 0), 0);
  return (
    <div className="grid">
      <Card title="Rapports de performance" wide right={<span className="ctl"><PeriodPicker compact /><select value={prof} onChange={(e) => setProf(e.target.value)} aria-label="Horizon"><option value="all">tous horizons</option>{PROFILES.map(([k]) => <option key={k} value={k}>{PROFILE_FR[k]}</option>)}</select></span>}>
        <Tabs value={rep} onChange={pickReport} items={REPORTS} />
        <p className="small muted">Période du rapport : <b>{describe(period)}</b> · {pdays.length} jour(s) archivé(s) dans la période{dates.length ? ` (archive : ${dates[0]} → ${dates[dates.length - 1]})` : ""} · {nScans} scan(s) horodaté(s). Chaque rapport peut utiliser n'importe quelles dates de début et de fin.</p>
        {dates.length > 0 && !pdays.length && <div className="note">Aucune donnée archivée dans cette période : l'archive commence le {dates[0]}.</div>}
        <div className="stats">
          <Stat label="Fiches publiées" value={plans.length} /><Stat label="Clôturées (stop/objectif/expirée)" value={closed.length} />
          <Stat label="Encore ouvertes" value={plans.filter((r) => r.outcome === "open").length} /><Stat label="Invalidées" value={rows.filter((r) => r.outcome === "invalidated").length} />
          <Stat label="Taux de réussite" value={rs.length ? pct(wins.length / rs.length, 0) : "—"} /><Stat label="Gain moyen / perte moyenne" value={wins.length && losses.length ? num(avg(wins)! / -avg(losses)!, 2) : "—"} />
          <Stat label="Résultat moyen" value={rs.length ? `${num(avg(rs), 2)} R` : "—"} /><Stat label="Résultat cumulé" value={rs.length ? `${num(rs.reduce((a, b) => a + b, 0), 2)} R` : "—"} />
          <Stat label="Drawdown (en R)" value={rs.length ? `${num(mdd, 2)} R` : "—"} tone="neg" />
        </div>
        <p className="small muted">{track.data?.label} Frais estimés déduits de chaque résultat ; slippage au-delà du stop non inclus. Performances réelles : aucune (trading réel désactivé).</p>
        <div className="row">
          <button onClick={() => downloadCsv(`rapport_${isoDay(period.from)}_${isoDay(period.to)}_fiches.csv`, rows)}>Exporter les fiches (CSV)</button>
          <button onClick={() => downloadCsv(`rapport_${isoDay(period.from)}_${isoDay(period.to)}_classement.csv`, agg.map((a) => ({ id: a.id, score_moyen: a.avg.toFixed(2), jours: a.days, jours_top10: a.top10 })))}>Exporter le classement moyen (CSV)</button>
          <button onClick={() => window.print()}>Imprimer / PDF</button>
        </div>
      </Card>
      <Card title="Suivi des fiches sur la période (théorique)" wide>
        <Table rows={plans} max={300} empty="Aucune fiche publiée dans cette période" cols={[{ key: "detected_at", label: "Détection", render: (r) => new Date(r.detected_at).toLocaleString("fr-FR", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) },
          { key: "profile", label: "Horizon", render: (r) => PROFILE_FR[r.profile] }, { key: "id", label: "Instrument", render: instCell }, { key: "direction", label: "Sens", render: (r) => <Badge tone={sideTone(side(r.direction))}>{side(r.direction)}</Badge> },
          { key: "entry", label: "Entrée", render: (r) => px(r.entry) }, { key: "stop", label: "Stop", render: (r) => px(r.stop) }, { key: "target", label: "Objectif", render: (r) => px(r.target) },
          { key: "outcome", label: "Issue", render: (r) => <Badge tone={r.outcome === "target" ? "pos" : r.outcome === "stop" ? "neg" : "muted"}>{({ target: "objectif atteint", stop: "stop touché", expired: "expirée", open: "en cours" } as Record<string, string>)[r.outcome] ?? r.outcome}</Badge> },
          { key: "r", label: "Résultat", render: (r) => r.r != null ? `${num(r.r, 2)} R` : r.r_mark != null ? <span className="muted">{num(r.r_mark, 2)} R (latent)</span> : "—" }, { key: "exit_date", label: "Sortie", render: (r) => r.exit_date ?? "—" }]} />
      </Card>
      <Card title="Classement moyen sur la période">
        <Table rows={agg.slice(0, 25)} empty="Aucun classement archivé dans la période" cols={[{ key: "id", label: "Instrument" }, { key: "avg", label: "Score moyen", render: (a) => num(a.avg, 1) }, { key: "days", label: "Jours" }, { key: "top10", label: "Jours dans le top 10" }]} />
      </Card>
      <Card title="Évolution du score d'un instrument" right={<select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Instrument">{(s?.instruments ?? []).map((i: Json) => <option key={i.id} value={i.id}>{i.id}</option>)}</select>}>
        {series.length > 1 ? <LineChart points={series as { time: number; value: number }[]} height={220} /> : <p className="muted">Une valeur par jour archivé ; au moins deux jours dans la période sont nécessaires.</p>}
      </Card>
      <Card title="Archive des classements (jamais écrasée)" wide right={<select value={day} onChange={(e) => setDay(e.target.value)} aria-label="Date archivée"><option value="">choisir une date…</option>{[...dates].reverse().map((d) => <option key={d} value={d}>{fmtDay(Date.parse(d) / 1000)}</option>)}</select>}>
        <p className="small muted">{dates.length} jour(s) archivé(s). Le fichier du jour garde le dernier scan de la journée ; chaque scan est en plus journalisé avec son horodatage (scans/AAAA-MM-JJ.json).</p>
        {past.data && <Table rows={past.data.global_ranking?.[prof === "all" ? "swing" : prof] ?? []} max={30} cols={[{ key: "rank", label: "#" }, { key: "name", label: "Instrument" }, { key: "group", label: "Marché", render: (r) => GROUP_FR[r.group] },
          { key: "direction", label: "Biais", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> }, { key: "score", label: "Score", render: (r) => num(r.score, 1) }]} />}
        {scans.length > 0 && <details><summary className="small">Scans horodatés de la période ({nScans})</summary>
          <Table rows={scans.flatMap((x) => x.scans.map((sc: Json) => ({ as_of: sc.as_of, top: (sc.ranking?.[prof === "all" ? "swing" : prof] ?? []).slice(0, 5).map((r: Json[]) => r[0]).join(", "), opps: (sc.opportunities?.[prof === "all" ? "swing" : prof] ?? []).length }))).reverse()} max={200}
            cols={[{ key: "as_of", label: "Scan (UTC)", render: (r) => r.as_of.replace("T", " ").slice(0, 16) }, { key: "top", label: "Top 5" }, { key: "opps", label: "Fiches" }]} />
        </details>}
      </Card>
    </div>
  );
}
