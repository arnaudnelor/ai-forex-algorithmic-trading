// 10. Actualités et événements — news & market intelligence, economic calendar, volatility watch,
// source status. Items link to the original publication; nothing is rewritten as fact.
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { Json } from "./api";
import { Badge, Card, downloadCsv, ErrorNote, Table, Tabs } from "./components";
import { ago, useJson } from "./mdata";
import { describe, isoDay } from "./period";
import { PeriodPicker } from "./PeriodPicker";
import { tzOf, useStore } from "./store";

const CAT_FR: Record<string, string> = {
  "Breaking News": "Breaking News", "Central Banks": "Banques centrales", Inflation: "Inflation", "Interest Rates": "Taux d'intérêt", Employment: "Emploi",
  Geopolitics: "Géopolitique", "Corporate Earnings": "Résultats d'entreprises", "Mergers & Acquisitions": "Fusions & acquisitions", Commodities: "Matières premières",
  Energy: "Énergie", Futures: "Futures", Forex: "Forex", Crypto: "Crypto", "Regulatory News": "Réglementation", General: "Général",
};
const IMP_FR: Record<string, string> = { low: "faible", medium: "moyenne", high: "élevée", critical: "critique" };
const IMP_TONE: Record<string, string> = { low: "muted", medium: "muted", high: "warn", critical: "neg" };
const TONE_FR: Record<string, string> = { positive: "positif", negative: "négatif", neutral: "neutre" };
const REL_FR: Record<string, string> = { "very high": "très élevée (source officielle)", high: "élevée (grand média)", medium: "moyenne (agrégateur / spécialisé)" };
const IMP_ORDER = ["low", "medium", "high", "critical"];
const MAX_DAYS = 92;

export function NewsPage() {
  const { period, settings } = useStore();
  const tz = tzOf(settings);
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") ?? "news";
  const to = Math.min(period.to, Date.now() / 1000);
  const from = Math.max(period.from, to - (MAX_DAYS - 1) * 86400);
  const clipped = from > period.from;
  const q = `from=${isoDay(from)}&to=${isoDay(to)}`;
  const news = useJson<Json>(`/api/news?${q}`, 300_000);
  const cal = useJson<Json>(`/api/calendar?${q}`, 900_000);
  const [cat, setCat] = useState("all");
  const [imp, setImp] = useState("low");
  const [inst, setInst] = useState("");
  const [src, setSrc] = useState("all");
  const clusters: Json[] = useMemo(() => (news.data?.clusters ?? []).filter((c: Json) =>
    (cat === "all" || c.categories.includes(cat)) && IMP_ORDER.indexOf(c.importance) >= IMP_ORDER.indexOf(imp)
    && (!inst || c.instruments.some((i: Json) => i.id.toLowerCase().includes(inst.toLowerCase())))
    && (src === "all" || c.sources.some((x: Json) => x.source === src))), [news.data, cat, imp, inst, src]);
  const sources = [...new Set((news.data?.feeds ?? []).map((f: Json) => f.name))] as string[];
  const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("fr-FR", { timeZone: tz, weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "date inconnue";

  return (
    <div className="grid">
      <Card title="Actualités financières et intelligence de marché" wide right={<PeriodPicker compact />}>
        <Tabs value={tab} onChange={(v) => setSp({ tab: v })} items={[["news", "Actualités"], ["calendar", "Calendrier économique"], ["vol", "Alertes de volatilité"], ["sources", "Sources"]]} />
        <p className="small muted">Période : {describe(period)}{clipped ? ` — limitée aux ${MAX_DAYS} derniers jours de la période par requête` : ""}. Heures affichées : {tz}.</p>
      </Card>

      {tab === "news" && <>
        <ErrorNote error={news.error} />
        <Card title={`Événements (${clusters.length}) — ${news.data?.counts?.articles ?? "…"} articles regroupés`} wide right={<button onClick={() => downloadCsv("actualites.csv", clusters.map((c) => ({ heure: c.last_seen, titre: c.lead.title, source: c.lead.source, lien: c.lead.link, importance: c.importance, categories: c.categories.join("|"), instruments: c.instruments.map((i: Json) => i.id).join("|"), sources: c.confirmations })))}>Exporter CSV</button>}>
          <div className="filters">
            <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Catégorie"><option value="all">Toutes les catégories</option>{Object.entries(CAT_FR).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <select value={imp} onChange={(e) => setImp(e.target.value)} aria-label="Importance minimale">{IMP_ORDER.map((k) => <option key={k} value={k}>importance ≥ {IMP_FR[k]}</option>)}</select>
            <select value={src} onChange={(e) => setSrc(e.target.value)} aria-label="Source"><option value="all">Toutes les sources</option>{sources.map((x) => <option key={x}>{x}</option>)}</select>
            <input className="search" placeholder="Instrument (ex. EURUSD, GC, NVDA)" value={inst} onChange={(e) => setInst(e.target.value)} aria-label="Filtrer par instrument" />
          </div>
          <p className="small muted">{news.data?.method} Le ton d'un titre n'est jamais assimilé à une direction future du marché.</p>
          {news.loading && !news.data && <p className="muted">chargement des flux…</p>}
          {news.data?.archive_missing_days?.length > 0 && <p className="small muted">Jours sans archive dans la période : {news.data?.archive_missing_days?.length} (l'archivage a commencé lors du premier passage du worker ; les flux publics ne conservent que les articles récents).</p>}
          {news.data && !clusters.length && <p className="empty">Aucune information ne correspond aux filtres sur cette période.</p>}
        </Card>
        {clusters.slice(0, 120).map((c) => (
          <div key={c.key} className={`card wide news ${c.importance}`}>
            <div className="news-h">
              <Badge tone={IMP_TONE[c.importance]}>importance {IMP_FR[c.importance]}</Badge>
              {c.categories.map((k: string) => <span key={k} className="chip">{CAT_FR[k] ?? k}</span>)}
              <span className="grow" />
              <span className="small muted">{when(c.lead.published)}</span>
            </div>
            <h3><a href={c.lead.link} target="_blank" rel="noreferrer">{c.lead.title}</a></h3>
            {c.lead.description && c.lead.description !== c.lead.title && <p className="small">{c.lead.description.slice(0, 280)}{c.lead.description.length > 280 ? "…" : ""} <span className="muted">(extrait fourni par {c.lead.source})</span></p>}
            <div className="news-meta small">
              <span>Source : <b>{c.lead.source}</b> · fiabilité {REL_FR[c.lead.reliability]}</span>
              <span>Ton du titre : <b>{TONE_FR[c.lead.tone]}</b> (lexique, pas une prévision)</span>
              <span>Horizon d'impact estimé : {c.lead.horizon}</span>
              <span>Nouveauté : {ago(c.last_seen)}</span>
            </div>
            {c.instruments.length > 0 && <div className="small">Instruments concernés : {c.instruments.slice(0, 12).map((i: Json) => <Link key={i.id} to={`/instrument/${i.id}`} className="chip" title={i.why}>{i.id}</Link>)}
              <div className="muted">Pourquoi : {[...new Set(c.instruments.map((i: Json) => i.why))].slice(0, 2).join(" ; ")}</div></div>}
            <p className="small">{c.lead.impact}</p>
            {c.confirmations > 1 && <details><summary className="small">Confirmé par {c.confirmations} sources · {c.sources.length} articles{c.divergence ? " · ⚠ divergences" : ""}</summary>
              {c.divergence && <p className="small warn">Divergence : {c.divergence === "sources differ in tone (some positive, some negative wording)" ? "les sources n'emploient pas le même ton (certaines positives, d'autres négatives)" : c.divergence}</p>}
              <ul className="plain small">{c.sources.map((x: Json) => <li key={x.link}>{when(x.published)} · <b>{x.source}</b> — <a className="link" href={x.link} target="_blank" rel="noreferrer">{x.title}</a> <span className="muted">({TONE_FR[x.tone]})</span></li>)}</ul>
            </details>}
          </div>
        ))}
      </>}

      {tab === "calendar" && <CalendarTab cal={cal} tz={tz} />}

      {tab === "vol" && <Card title="Instruments exposés à un risque de volatilité (48 h)" wide>
        <p className="small muted">Combinaison des événements à fort impact du calendrier (dans les 48 h) et des actualités critiques ou confirmées par plusieurs sources (24 h). Indique un risque — hausse de volatilité, gaps, liquidité dégradée, risque d'exécution — jamais une direction ni une certitude.</p>
        <Table rows={news.data?.volatility_watch ?? []} empty="Aucun instrument signalé actuellement" cols={[{ key: "id", label: "Instrument", render: (r) => <Link className="link" to={`/instrument/${r.id}`}>{r.id}</Link> },
          { key: "reasons", label: "Déclencheurs", render: (r) => <span className="small">{r.reasons.join(" · ")}</span> },
          { key: "risks", label: "Risques", render: (r) => <span className="small">{r.risks.map((x: string) => ({ "volatility spike": "pic de volatilité", "sudden moves": "mouvements brusques", "wider spreads / thinner liquidity": "spreads plus larges / liquidité réduite", "slippage on stops": "glissement sur les stops", "trend change risk": "risque de changement de tendance", "gap risk at the next open": "risque de gap à l'ouverture", "execution risk": "risque d'exécution" } as Record<string, string>)[x] ?? x).join(", ")}</span> }]} />
      </Card>}

      {tab === "sources" && <>
        <Card title="Flux connectés (état en direct)" wide>
          <Table rows={news.data?.feeds ?? []} cols={[{ key: "name", label: "Source" }, { key: "tier", label: "Type", render: (r) => ({ official: "officielle", major: "grand média", specialist: "spécialisée", aggregator: "agrégateur" } as Record<string, string>)[r.tier] },
            { key: "ok", label: "État", render: (r) => <Badge tone={r.ok ? "pos" : "neg"}>{r.ok ? "connecté" : "erreur"}</Badge> }, { key: "items", label: "Articles", render: (r) => r.items ?? "—" },
            { key: "latest", label: "Dernière publication", render: (r) => r.latest ? when(r.latest) : "—" }, { key: "ms", label: "Temps de réponse", render: (r) => `${r.ms} ms` }, { key: "error", label: "Erreur", render: (r) => <span className="small neg">{r.error ?? ""}</span> }]} />
          <p className="small muted">Titres, liens et descriptions courtes publiés par les éditeurs dans leurs flux RSS/Atom publics. Aucun contenu payant n'est contourné. Une source qui refuse l'accès automatisé reste affichée en erreur.</p>
        </Card>
        <Card title="Sources demandées mais non connectées" wide>
          <Table rows={news.data?.unavailable_sources ?? []} cols={[{ key: "name", label: "Source" }, { key: "reason", label: "Raison" }]} />
        </Card>
      </>}
    </div>
  );
}

function CalendarTab({ cal, tz }: { cal: { data: Json | null; error: string | null }; tz: string }) {
  const [ccy, setCcy] = useState("all");
  const [imp, setImp] = useState("all");
  const ev: Json[] = (cal.data?.events ?? []).filter((e: Json) => (ccy === "all" || e.currency === ccy) && (imp === "all" || e.impact === imp));
  const ccys = [...new Set((cal.data?.events ?? []).map((e: Json) => e.currency))].sort() as string[];
  const now = new Date().toISOString();
  return (
    <Card title="Calendrier économique" wide right={<span className="ctl">
      <select value={ccy} onChange={(e) => setCcy(e.target.value)} aria-label="Devise"><option value="all">Toutes devises / pays</option>{ccys.map((c) => <option key={c}>{c}</option>)}</select>
      <select value={imp} onChange={(e) => setImp(e.target.value)} aria-label="Importance"><option value="all">Toutes importances</option><option value="high">Forte</option><option value="medium">Moyenne</option><option value="low">Faible</option><option value="holiday">Jour férié</option></select>
      <button onClick={() => downloadCsv("calendrier.csv", ev)}>CSV</button></span>}>
      <ErrorNote error={cal.error} />
      <p className="small muted">{cal.data?.limitations} Données disponibles : {cal.data?.available?.first ? `${cal.data.available.first.slice(0, 10)} → ${cal.data.available.last.slice(0, 10)}` : "—"} · {cal.data?.archive}.</p>
      <Table rows={ev} max={400} empty="Aucun événement disponible pour cette période (source gratuite : semaine en cours + archive constituée depuis la mise en service)" cols={[
        { key: "date", label: "Date", render: (e) => <span className={e.date < now ? "muted" : ""}>{new Date(e.date).toLocaleDateString("fr-FR", { timeZone: tz, weekday: "long", day: "numeric", month: "short", year: "numeric" })}</span> },
        { key: "time", label: "Heure", render: (e) => new Date(e.date).toLocaleTimeString("fr-FR", { timeZone: tz, hour: "2-digit", minute: "2-digit" }) },
        { key: "country", label: "Pays" }, { key: "currency", label: "Devise" }, { key: "title", label: "Événement", render: (e) => <b>{e.title}</b> },
        { key: "impact", label: "Importance", render: (e) => <Badge tone={e.impact === "high" ? "neg" : e.impact === "medium" ? "warn" : "muted"}>{({ high: "forte", medium: "moyenne", low: "faible", holiday: "férié" } as Record<string, string>)[e.impact] ?? e.impact}</Badge> },
        { key: "forecast", label: "Prévision", render: (e) => e.forecast ?? "—" }, { key: "previous", label: "Précédent", render: (e) => e.previous ?? "—" },
        { key: "actual", label: "Publié", render: (e) => e.actual ?? <span className="muted small">non fourni</span> },
        { key: "surprise", label: "Écart", render: (e) => e.actual && e.forecast ? `${e.actual} vs ${e.forecast}` : <span className="muted small">n.d.</span> },
        { key: "st", label: "", render: (e) => e.date < now ? <span className="small muted">passé</span> : <span className="small pos">à venir</span> },
      ]} />
    </Card>
  );
}
