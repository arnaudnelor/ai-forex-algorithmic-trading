// 14. Paramètres — notifications (in-app + Telegram), display, data quality per provider.
import { useMemo } from "react";
import type { Json } from "./api";
import { Badge, Card, Table } from "./components";
import { ago, useData, useJson } from "./mdata";
import { ALERT_KINDS, tzOf, useStore } from "./store";

export function SettingsPage() {
  const { settings, update } = useStore();
  const status = useData<Json>("status.json", 300_000);
  const latest = useData<Json>("latest.json", 300_000);
  const news = useJson<Json>("/api/news", 600_000);
  const cal = useJson<Json>("/api/calendar", 1_800_000);
  const health = useJson<Json>("/api/health", 120_000);
  const N = settings.notify;
  const setN = (f: (n: typeof N) => typeof N) => update((s) => ({ ...s, notify: f(s.notify) }));

  const providers = useMemo(() => {
    const m: Record<string, Json> = {};
    const inst: Record<string, Json> = Object.fromEntries((latest.data?.instruments ?? []).map((i: Json) => [i.id, i]));
    for (const p of status.data?.providers ?? []) {
      const k = p.used ?? "— aucune source —";
      const r = (m[k] ??= { provider: k, instruments: 0, ids: [], stale: 0, quality: [] as number[], delay: new Set<string>(), last: "" });
      r.instruments++;
      r.ids.push(p.asset_id);
      const i = inst[p.asset_id];
      if (i) {
        if (i.data_status.stale) r.stale++;
        r.quality.push(i.data_status.quality_score ?? 1);
        r.delay.add(i.data_status.delay);
        if (i.data_status.last_bar > r.last) r.last = i.data_status.last_bar;
      }
    }
    return Object.values(m).map((r) => ({ ...r, quality: r.quality.length ? r.quality.reduce((a: number, b: number) => a + b, 0) / r.quality.length : null, delay: [...r.delay].join(", ") }));
  }, [status.data, latest.data]);

  return (
    <div className="grid">
      <Card title="Notifications" wide>
        <label className="switch"><input type="checkbox" checked={N.inApp} onChange={(e) => setN((n) => ({ ...n, inApp: e.target.checked }))} /> Notifications dans l'application (cloche de l'en-tête)</label>
        <div className="row">
          <label>Gravité minimale <select value={N.minSeverity} onChange={(e) => setN((n) => ({ ...n, minSeverity: e.target.value as typeof N.minSeverity }))}><option value="info">information</option><option value="warning">avertissement</option><option value="critical">critique</option></select></label>
          <label>Instruments suivis (vide = tous) <input className="search" value={N.watchlist.join(", ")} placeholder="EURUSD, GC, NVDA" onChange={(e) => setN((n) => ({ ...n, watchlist: e.target.value.split(/[,\s]+/).map((x) => x.trim().toUpperCase()).filter(Boolean) }))} /></label>
        </div>
        <div className="checks">{ALERT_KINDS.map(([k, l]) => <label key={k}><input type="checkbox" checked={N.kinds[k] !== false} onChange={(e) => setN((n) => ({ ...n, kinds: { ...n.kinds, [k]: e.target.checked } }))} /> {l}</label>)}</div>
        <p className="small muted">Anti-spam : une même alerte n'est pas répétée pendant 24 h ; les alertes touchant plusieurs instruments sont fusionnées. Préférences enregistrées dans ce navigateur.</p>
        <h4>Telegram</h4>
        <p className="small">Le worker envoie les alertes de gravité ≥ « avertissement » sur Telegram si deux secrets sont définis dans GitHub (Settings → Secrets and variables → Actions) : <code>QF_TELEGRAM_BOT_TOKEN</code> (créé avec @BotFather) et <code>QF_TELEGRAM_CHAT_ID</code>. Seuil modifiable par la variable <code>QF_TELEGRAM_MIN_SEVERITY</code>. État actuel : non vérifiable depuis le navigateur (les secrets ne sont jamais exposés au site).</p>
      </Card>
      <Card title="Affichage">
        <label>Fuseau horaire des heures affichées <select value={settings.tz} onChange={(e) => update((s) => ({ ...s, tz: e.target.value as "local" | "UTC" }))}><option value="local">local ({Intl.DateTimeFormat().resolvedOptions().timeZone})</option><option value="UTC">UTC</option></select></label>
        <p className="small muted">Actuel : {tzOf(settings)}. Les périodes d'analyse sont toujours définies en jours UTC.</p>
      </Card>
      <Card title="Profil">
        <p className="small">Terminal personnel, sans compte utilisateur. Accès protégeable par mot de passe via la variable Vercel <code>DASHBOARD_PASSWORD</code> — protection actuelle : <Badge tone={health.data?.auth ? "pos" : "warn"}>{health.data ? (health.data.auth ? "activée" : "site public") : "…"}</Badge></p>
        <p className="small">Exécution : <Badge tone="muted">{health.data?.live_trading ?? "désactivée"}</Badge></p>
      </Card>
      <Card title="Qualité et fiabilité des données — prix" wide>
        <p className="small muted">Dernier scan : {status.data?.as_of ? `${status.data.as_of.replace("T", " ").slice(0, 16)} UTC (${ago(status.data.as_of)})` : "…"} · durée {status.data?.duration_s ?? "—"} s · {status.data?.failures?.length ?? 0} instrument(s) sans données.</p>
        <Table rows={providers} cols={[{ key: "provider", label: "Fournisseur" }, { key: "instruments", label: "Instruments couverts" },
          { key: "delay", label: "Nature des données", render: (r) => <span className="small">{r.delay || "—"}</span> },
          { key: "last", label: "Dernière barre", render: (r) => r.last || "—" }, { key: "quality", label: "Qualité moyenne", render: (r) => (r.quality == null ? "—" : r.quality.toFixed(2)) },
          { key: "stale", label: "Périmées", render: (r) => r.stale ? <span className="warn">{r.stale}</span> : 0 },
          { key: "state", label: "État", render: (r) => <Badge tone={r.provider.startsWith("—") ? "neg" : r.provider.startsWith("yahoo") ? "warn" : "muted"}>{r.provider.startsWith("—") ? "indisponible" : "connecté"}</Badge> }]} />
        <Table rows={status.data?.failures ?? []} empty="Aucune défaillance au dernier scan" cols={[{ key: "asset_id", label: "Instrument sans données" }, { key: "attempts", label: "Tentatives", render: (r) => <span className="small">{r.attempts.map((a: Json) => `${a.provider}: ${a.error ?? a.status}`).join(" · ")}</span> }]} />
        <p className="small muted">Classification : <b>temps réel</b> — aucune source connectée ; <b>temps réel avec délai</b> / <b>différé</b> — Yahoo (non officiel, délai variable selon la bourse, souvent 15–20 min pour les actions), Binance (crypto, quasi temps réel mais traité ici comme différé) ; <b>historique</b> — barres journalières stockées, BCE (clôture seule), fichiers locaux.</p>
      </Card>
      <Card title="Qualité et fiabilité des données — actualités et calendrier" wide>
        <Table rows={[...(news.data?.feeds ?? []).map((f: Json) => ({ ...f, kind: "actualités" })), ...(cal.data?.sources ?? []).map((f: Json) => ({ name: f.url.split("/").pop(), ok: f.ok, items: f.events, error: f.error, kind: "calendrier" }))]}
          cols={[{ key: "kind", label: "Type" }, { key: "name", label: "Source" }, { key: "ok", label: "Connexion", render: (r) => <Badge tone={r.ok ? "pos" : "neg"}>{r.ok ? "OK" : "erreur"}</Badge> }, { key: "items", label: "Éléments", render: (r) => r.items ?? "—" },
            { key: "latest", label: "Dernière publication", render: (r) => (r.latest ? ago(r.latest) : "—") }, { key: "ms", label: "Réception", render: (r) => (r.ms ? `${r.ms} ms` : "—") }, { key: "error", label: "Erreur", render: (r) => <span className="small neg">{r.error ?? ""}</span> }]} />
        <p className="small muted">Vérifié à l'instant de l'affichage (cache 5 min).</p>
      </Card>
    </div>
  );
}
