// Multi-asset dashboards (1-12). All numbers come from the scan snapshots (data/market) or the
// research/simulation exports; labels state whether a figure is historical, backtested,
// hypothetical or simulated.
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ChartPro } from "./ChartPro";
import type { Json } from "./api";
import { Badge, Bars, Card, ErrorNote, Heatmap, LineChart, Stat, Table } from "./components";
import { GROUPS, PROFILES, ago, dirLabel, dirTone, num, pct, px, useData } from "./mdata";

type Snap = Json;

function useLatest() {
  return useData<Snap>("latest.json", 120_000);
}

function DataBanner({ s }: { s: Snap | null }) {
  if (!s) return null;
  const stale = s.instruments?.filter((i: Json) => i.data_status?.stale).length ?? 0;
  const providers: Record<string, number> = {};
  for (const i of s.instruments ?? []) providers[i.data_status?.provider ?? "?"] = (providers[i.data_status?.provider ?? "?"] ?? 0) + 1;
  return (
    <div className="databar">
      <span>Scan <b>{ago(s.as_of)}</b> ({s.as_of?.replace("T", " ").slice(0, 16)} UTC)</span>
      <span>{s.counts?.with_data}/{s.counts?.universe} instruments with data</span>
      <span>Sources: {Object.entries(providers).map(([k, v]) => `${k} ${v}`).join(" · ")}</span>
      {stale > 0 && <Badge tone="warn">{stale} stale</Badge>}
      <span className="muted">Delayed / unofficial market data · not real-time · {s._source}</span>
    </div>
  );
}

function ProfilePicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <div className="seg">{PROFILES.map(([k, l]) => <button key={k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{l}</button>)}</div>;
}

function GroupPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <div className="seg scroll">{["All", ...GROUPS].map((g) => <button key={g} className={value === g ? "on" : ""} onClick={() => onChange(g)}>{g}</button>)}</div>;
}

const instCell = (r: Json) => <Link to={`/instrument/${r.id}`} className="link">{r.name ?? r.id}<span className="muted small"> {r.id}</span></Link>;

/* ============================================================ 1. GLOBAL MARKET OVERVIEW */
export function OverviewPage() {
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState("swing");
  const ca: Json[] = s?.class_attractiveness?.[prof] ?? [];
  const sum = s?.summaries?.daily ?? {};
  const ch = s?.changes?.[prof] ?? {};
  const best = ca[0];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <div className="wide"><DataBanner s={s} /></div>
      <Card title="Where are the opportunities? (market attractiveness)" wide right={<ProfilePicker value={prof} onChange={setProf} />}>
        {best && <p className="lead">Most attractive market for <b>{PROFILES.find((p) => p[0] === prof)?.[1]}</b> right now: <b>{best.group}</b> (top-3 mean score {num(best.top_mean_score, 0)}).
          {ca.find((c) => c.group === "Forex") && ca.find((c) => c.group === "Stocks") && <> Forex {num(ca.find((c) => c.group === "Forex")!.top_mean_score, 0)} vs Stocks {num(ca.find((c) => c.group === "Stocks")!.top_mean_score, 0)}.</>}
          <span className="muted"> Scores describe current quantitative conditions, not future returns.</span></p>}
        <div className="cards">
          {ca.map((c) => (
            <Link to={`/market/${c.group}`} key={c.group} className="mcard">
              <div className="mcard-h"><b>{c.group}</b><span className="score">{num(c.top_mean_score, 0)}</span></div>
              <div className="bar"><div style={{ width: `${Math.min(100, c.top_mean_score)}%` }} /></div>
              <div className="small muted">{c.instruments} instruments · {pct(c.share_score_60plus, 0)} score ≥ 60</div>
              <div className="small"><span className="pos">▲ {pct(c.bullish_share, 0)}</span> <span className="neg">▼ {pct(c.bearish_share, 0)}</span></div>
              <div className="small muted">Leaders: {c.leaders.join(", ")}</div>
            </Link>
          ))}
        </div>
      </Card>
      <Card title="Today: biggest gainers"><Table rows={(sum.top_gainers ?? []).filter((r: Json) => r.chg_1d > 0)} empty="No instrument up today" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Market" }, { key: "chg_1d", label: "1 day", render: (r) => <span className="pos">{pct(r.chg_1d)}</span> }]} /></Card>
      <Card title="Today: biggest losers"><Table rows={(sum.top_losers ?? []).filter((r: Json) => r.chg_1d < 0)} empty="No instrument down today" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Market" }, { key: "chg_1d", label: "1 day", render: (r) => <span className="neg">{pct(r.chg_1d)}</span> }]} /></Card>
      <Card title="Unusual volatility today">
        <Table rows={sum.unusual_volatility ?? []} empty="No unusual moves (|move| < 2.5σ and range < 2× ATR)" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Market" },
          { key: "move_z_1d", label: "Move (σ)", render: (r) => num(r.move_z_1d, 1) }, { key: "tr_over_atr", label: "Range / ATR", render: (r) => num(r.tr_over_atr, 1) }]} />
      </Card>
      <Card title="Strongest momentum (63-day, risk-adjusted)">
        <Table rows={sum.strongest_momentum ?? []} cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Market" },
          { key: "mom_t_63", label: "t-stat", render: (r) => <span className={r.mom_t_63 >= 0 ? "pos" : "neg"}>{num(r.mom_t_63, 2)}</span> },
          { key: "direction", label: "Trend", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> }]} />
      </Card>
      <Card title="Market moves by asset class (today)">
        <Bars data={Object.fromEntries(Object.entries(sum.by_group ?? {}).map(([g, v]) => [g, ((v as Json).avg_change ?? 0) * 100]))} unit="%" />
      </Card>
      <Card title="What changed since the previous scan day">
        {ch.available ? <>
          <p className="small muted">vs {ch.previous_as_of?.slice(0, 10)} ({PROFILES.find((p) => p[0] === prof)?.[1]} ranking)</p>
          <p>Entered top 10: {ch.entered_top?.length ? ch.entered_top.join(", ") : "—"} · Left top 10: {ch.left_top?.length ? ch.left_top.join(", ") : "—"}</p>
          <Table rows={[...(ch.biggest_risers ?? []).slice(0, 5), ...(ch.biggest_fallers ?? []).slice(0, 5)]} cols={[{ key: "id", label: "Instrument" }, { key: "previous_rank", label: "Was" }, { key: "rank", label: "Now" },
            { key: "change", label: "Δ", render: (r) => <span className={r.change > 0 ? "pos" : "neg"}>{r.change > 0 ? "+" : ""}{r.change}</span> }]} />
        </> : <p className="muted">{ch.note ?? "History builds up from the first scan day."}</p>}
      </Card>
      <Card title="Instruments to avoid now" wide>
        <Table rows={s?.avoid ?? []} empty="Nothing flagged" cols={[{ key: "id", label: "Instrument", render: instCell }, { key: "group", label: "Market" }, { key: "score", label: "Score", render: (r) => num(r.score, 0) },
          { key: "reasons", label: "Why", render: (r) => <span className="clip wrap">{r.reasons.join(" · ")}</span> }]} />
      </Card>
    </div>
  );
}

/* ============================================================ 2. GLOBAL OPPORTUNITY RANKING */
export function RankingPage() {
  const { data: s, error } = useLatest();
  const hist = useData<Json>("rank_history.json", 600_000);
  const [prof, setProf] = useState("swing");
  const [grp, setGrp] = useState("All");
  const [sel, setSel] = useState<string | null>(null);
  const rows: Json[] = (s?.global_ranking?.[prof] ?? []).filter((r: Json) => grp === "All" || r.group === grp);
  const byId: Record<string, Json> = useMemo(() => Object.fromEntries((s?.instruments ?? []).map((i: Json) => [i.id, i])), [s]);
  const pastRank = (id: string, back: number) => {
    const days = Object.keys(hist.data?.days ?? {}).sort();
    const d = days[days.length - 1 - back];
    return d ? hist.data!.days[d]?.[prof]?.[id]?.[0] : undefined;
  };
  const inst = sel ? byId[sel] : null;
  const rk = inst?.ranking?.[prof];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <div className="wide"><DataBanner s={s} /></div>
      {inst && rk && (
        <Card title={`${inst.name} — why it ranks #${rows.find((r) => r.id === inst.id)?.rank ?? "?"}`} wide right={<button className="link" onClick={() => setSel(null)}>close</button>}>
          <div className="two">
            <div>
              <p><Badge tone={dirTone(rk.direction)}>{dirLabel(rk.direction)}</Badge> score <b>{num(rk.score, 1)}</b> · reliability <b>{rk.reliability}</b>{rk.reliability_reasons?.length ? ` (${rk.reliability_reasons.join("; ")})` : ""}</p>
              <p className="pos">Supports: {rk.why_high.join(", ") || "—"}</p>
              <p className="neg">Holds it back: {rk.why_low.join(", ") || "—"}</p>
              <Bars data={Object.fromEntries(Object.entries(rk.components).map(([k, v]) => [k, (v as number) * 100]))} unit="" />
              <p className="small muted">Components are 0–100 (50 = neutral). Backtested rule performance: {inst.history?.best_engine ? `${inst.history.best_engine}, n=${inst.history.n_trades}, expectancy ${num(inst.history.expectancy_r, 2)}R (95% CI low ${num(inst.history.expectancy_r_ci_low, 2)}R) — backtested, not a forecast` : "not validated"}.</p>
              <Link className="link" to={`/instrument/${inst.id}`}>Open full analysis & chart →</Link>
            </div>
            <div><ChartPro id={inst.id} initialTf="1d" plan={inst.plans?.[prof] ? { entry: inst.plans[prof].entry, stop: inst.plans[prof].stop, target: inst.plans[prof].target, label: prof } : null} /></div>
          </div>
        </Card>
      )}
      <Card title="Global opportunity ranking" wide right={<span className="ctl"><ProfilePicker value={prof} onChange={setProf} /><GroupPicker value={grp} onChange={setGrp} /></span>}>
        <p className="small muted">Transparent score 0–100 = weighted momentum, trend, relative strength, volatility, liquidity, costs, risk/reward, regime and backtested rule performance, with penalties for over-extension and stale data. Weights for this profile: {Object.entries(s?.profiles?.[prof]?.weights ?? {}).filter(([, w]) => (w as number) > 0).map(([k, w]) => `${k} ${(w as number * 100).toFixed(0)}%`).join(", ")}.</p>
        <Table rows={rows} max={150} cols={[
          { key: "rank", label: "#" }, { key: "id", label: "Instrument", render: (r) => <button className="link" onClick={() => { setSel(r.id); window.scrollTo({ top: 0, behavior: "smooth" }); }}>{r.name} <span className="muted small">{r.id}</span></button> },
          { key: "group", label: "Market" }, { key: "direction", label: "Direction", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> },
          { key: "score", label: "Score", render: (r) => <span className="scorecell"><span style={{ width: `${r.score}%` }} />{num(r.score, 1)}</span> },
          { key: "reliability", label: "Reliability", render: (r) => <Badge tone={r.reliability === "High" ? "pos" : r.reliability === "Medium" ? "warn" : "neg"}>{r.reliability}</Badge> },
          { key: "prev", label: "Rank 1d / 5d / 21d ago", render: (r) => <span className="muted">{[1, 5, 21].map((b) => pastRank(r.id, b) ?? "—").join(" / ")}</span> },
          { key: "why", label: "Main reasons", render: (r) => <span className="clip">{(byId[r.id]?.ranking?.[prof]?.why_high ?? []).join(", ")}</span> },
        ]} />
      </Card>
    </div>
  );
}

/* ============================================================ 3-7. MARKET TERMINALS */
export function MarketPage() {
  const { group = "Forex" } = useParams();
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState(group === "Forex" ? "day" : "swing");
  const [sector, setSector] = useState("All");
  const nav = useNavigate();
  const all: Json[] = (s?.instruments ?? []).filter((i: Json) => i.group === group);
  const sectors = Array.from(new Set(all.map((i) => i.sector).filter(Boolean))) as string[];
  const rows = all.filter((i) => sector === "All" || i.sector === sector).sort((a, b) => b.ranking[prof].score - a.ranking[prof].score);
  const isFut = group === "Futures" || group === "Commodities";
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <div className="wide seg scroll">{GROUPS.map((g) => <button key={g} className={g === group ? "on" : ""} onClick={() => nav(`/market/${g}`)}>{g}</button>)}</div>
      <Card title={`${group} terminal`} wide right={<span className="ctl"><ProfilePicker value={prof} onChange={setProf} />
        {sectors.length > 1 && <select value={sector} onChange={(e) => setSector(e.target.value)}><option>All</option>{sectors.map((x) => <option key={x}>{x}</option>)}</select>}</span>}>
        {group === "Forex" && <p className="small muted">Scalping/day profiles use hourly bars and cost-to-volatility ratios; tick-level scalping signals with bid/ask live in the local engine (Signals page) once intraday data is collected.</p>}
        {group === "Indices" && <p className="small muted">Cash indices are not directly tradable — use the matching index futures (Futures terminal), CFDs or ETFs.</p>}
        <Table rows={rows} max={200} empty="No data for this market yet (waiting for the scheduled scan)" cols={[
          { key: "id", label: "Instrument", render: instCell },
          ...(group === "Stocks" ? [{ key: "sector", label: "Sector" }] : []),
          { key: "price", label: "Price", render: (r: Json) => px(r.metrics.price) },
          { key: "d", label: "1D", render: (r: Json) => <span className={r.metrics.chg_1d >= 0 ? "pos" : "neg"}>{pct(r.metrics.chg_1d)}</span> },
          { key: "w", label: "1W", render: (r: Json) => <span className={r.metrics.chg_5d >= 0 ? "pos" : "neg"}>{pct(r.metrics.chg_5d)}</span> },
          { key: "m", label: "1M", render: (r: Json) => <span className={r.metrics.chg_21d >= 0 ? "pos" : "neg"}>{pct(r.metrics.chg_21d)}</span> },
          { key: "vol", label: "Vol 20d", render: (r: Json) => pct(r.metrics.vol_20d, 1) },
          { key: "rsi", label: "RSI", render: (r: Json) => num(r.metrics.rsi14, 0) },
          { key: "macd", label: "MACD h", render: (r: Json) => <span className={r.metrics.macd_hist >= 0 ? "pos" : "neg"}>{r.metrics.macd_hist >= 0 ? "▲" : "▼"}</span> },
          { key: "atr", label: "ATR %", render: (r: Json) => pct(r.metrics.atr_pct, 2) },
          { key: "adx", label: "ADX", render: (r: Json) => num(r.metrics.adx14, 0) },
          { key: "dd", label: "From 52w high", render: (r: Json) => pct(r.metrics.drawdown_now, 1) },
          ...(group === "Stocks" ? [{ key: "liq", label: "$ vol 20d", render: (r: Json) => r.metrics.avg_dollar_volume_20d ? `${num(r.metrics.avg_dollar_volume_20d / 1e6, 0)}M` : "—" }] : []),
          ...(isFut ? [{ key: "fut", label: "Front / roll", render: (r: Json) => r.futures ? <span className={r.futures.in_roll_window ? "warn" : ""}>{r.futures.days_to_roll < 0 ? `${r.futures.recommended_active.code} (rolled)` : `${r.futures.front.code} · roll ${r.futures.days_to_roll}d`}</span> : "—" }] : []),
          { key: "regime", label: "Regime", render: (r: Json) => <span className="small">{r.metrics.regime}</span> },
          { key: "dir", label: "Bias", render: (r: Json) => <Badge tone={dirTone(r.ranking[prof].direction)}>{dirLabel(r.ranking[prof].direction)}</Badge> },
          { key: "score", label: "Score", render: (r: Json) => <b>{num(r.ranking[prof].score, 0)}</b> },
          { key: "src", label: "Data", render: (r: Json) => <span className={`small ${r.data_status.stale ? "warn" : "muted"}`} title={r.data_status.delay}>{r.data_status.provider}{r.data_status.stale ? " (stale)" : ""}</span> },
        ]} />
      </Card>
      {group === "Futures" && <FuturesCard s={s} />}
    </div>
  );
}

function FuturesCard({ s }: { s: Snap | null }) {
  const fut = (s?.instruments ?? []).filter((i: Json) => i.futures);
  return (
    <Card title="Contracts, expiration & roll calendar" wide>
      <p className="small muted">{fut[0]?.futures?.methodology}</p>
      <Table rows={fut} cols={[
        { key: "id", label: "Root", render: (r) => <b>{r.futures.root}</b> }, { key: "name", label: "Contract" }, { key: "ex", label: "Exchange", render: (r) => r.futures.exchange },
        { key: "mult", label: "Size", render: (r) => r.futures.multiplier }, { key: "tick", label: "Tick", render: (r) => r.futures.tick },
        { key: "months", label: "Cycle", render: (r) => r.futures.listing_months },
        { key: "front", label: "Front", render: (r) => r.futures.front.code }, { key: "ltd", label: "Last trade (approx.)", render: (r) => r.futures.front.last_trade },
        { key: "roll", label: "Roll date", render: (r) => r.futures.front.roll_date },
        { key: "dtr", label: "Days to roll", render: (r) => r.futures.days_to_roll < 0 ? <span className="warn">roll date passed → {r.futures.recommended_active.code}</span> : <span className={r.futures.days_to_roll <= 5 ? "warn" : ""}>{r.futures.days_to_roll}</span> },
        { key: "act", label: "Trade this contract", render: (r) => <b>{r.futures.recommended_active.code}</b> },
      ]} />
    </Card>
  );
}

/* ============================================================ instrument detail (from any table) */
export function InstrumentPage() {
  const { id = "" } = useParams();
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState("swing");
  const i: Json | undefined = (s?.instruments ?? []).find((x: Json) => x.id === id);
  const m = i?.metrics ?? {};
  const plan = i?.plans?.[prof];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title={i ? `${i.name} (${i.id}) · ${i.group}${i.sector ? " · " + i.sector : ""}` : id} wide right={<ProfilePicker value={prof} onChange={setProf} />}>
        <ChartPro id={id} plan={plan ? { entry: plan.entry, stop: plan.stop, target: plan.target, label: `${prof} ${plan.direction}` } : null} />
      </Card>
      {i && <>
        <Card title="Quantitative profile (historical data)">
          <div className="stats">
            <Stat label="Price" value={px(m.price)} /><Stat label="1 day" value={pct(m.chg_1d)} tone={m.chg_1d >= 0 ? "pos" : "neg"} />
            <Stat label="1 week" value={pct(m.chg_5d)} tone={m.chg_5d >= 0 ? "pos" : "neg"} /><Stat label="1 month" value={pct(m.chg_21d)} tone={m.chg_21d >= 0 ? "pos" : "neg"} />
            <Stat label="YTD" value={pct(m.ytd)} /><Stat label="Realised vol 20d" value={pct(m.vol_20d, 1)} /><Stat label="Hist. vol 1y" value={pct(m.vol_252d, 1)} />
            <Stat label="Vol percentile" value={pct(m.vol_percentile, 0)} /><Stat label="RSI 14" value={num(m.rsi14, 0)} /><Stat label="ADX 14" value={num(m.adx14, 0)} />
            <Stat label="ATR 14" value={px(m.atr14)} /><Stat label="Max DD 1y" value={pct(m.max_drawdown_252d, 1)} tone="neg" />
            <Stat label="Sharpe 63d" value={num(m.sharpe_63d)} /><Stat label="Sharpe 1y" value={num(m.sharpe_252d)} /><Stat label="Regime" value={<span className="small">{m.regime}</span>} />
            <Stat label="Avg volume 20d" value={m.avg_volume_20d ? num(m.avg_volume_20d, 0) : "n/a"} />
          </div>
          <p className="small muted">Data: {i.data_status.provider} · {i.data_status.delay} · last bar {i.data_status.last_bar} · quality {num(i.data_status.quality_score, 2)}{i.data_status.close_only ? " · close-only source" : ""}. Trading hours: {i.trading_hours ?? "—"}. Estimated round-trip cost {i.cost_bps} bps (assumption).</p>
        </Card>
        <Card title={`Ranking explanation — ${PROFILES.find((p) => p[0] === prof)?.[1]}`}>
          <p><Badge tone={dirTone(i.ranking[prof].direction)}>{dirLabel(i.ranking[prof].direction)}</Badge> score <b>{num(i.ranking[prof].score, 1)}</b>, reliability <b>{i.ranking[prof].reliability}</b></p>
          <p className="pos">Supports: {i.ranking[prof].why_high.join(", ") || "—"}</p>
          <p className="neg">Holds it back: {i.ranking[prof].why_low.join(", ") || "—"}</p>
          <Bars data={Object.fromEntries(Object.entries(i.ranking[prof].components).map(([k, v]) => [k, (v as number) * 100]))} />
          <p className="small muted">Main risks: {i.risks.join("; ")}</p>
        </Card>
        {plan && <PlanCard o={{ ...i, plan, score: i.ranking[prof].score }} />}
      </>}
    </div>
  );
}

/* ============================================================ 9. OPPORTUNITY DISCOVERY */
function PlanCard({ o }: { o: Json }) {
  const p = o.plan;
  return (
    <Card title={`${o.name} · ${o.group} · ${p.direction}`} right={<span><Badge tone={dirTone(p.direction === "Bullish" ? 1 : -1)}>score {num(o.score, 0)}</Badge></span>}>
      <div className="kv">
        <div><span>Current price</span><b>{px(o.price ?? o.metrics?.price)}</b></div>
        <div><span>Entry zone</span><b>{px(p.entry_zone[0])} – {px(p.entry_zone[1])}</b></div>
        <div><span>Stop-loss ({p.stop_basis})</span><b className="neg">{px(p.stop)}</b></div>
        <div><span>Target ({p.target_basis})</span><b className="pos">{px(p.target)}</b></div>
        <div><span>Risk / reward</span><b>{num(p.risk_reward, 2)}</b></div>
        <div><span>Expected holding</span><b>{p.holding_period}</b></div>
        <div><span>Volatility (20d)</span><b>{pct(o.vol_20d ?? o.metrics?.vol_20d, 1)}</b></div>
        <div><span>Estimated costs</span><b>{num(p.estimated_costs)} ({num(p.costs_in_R, 2)}R)</b></div>
      </div>
      <table className="scen">
        <thead><tr><th>Scenario (hypothetical)</th><th>P&L</th><th>% capital</th><th>Assumption</th></tr></thead>
        <tbody>{p.scenarios.map((x: Json) => <tr key={x.scenario}><td>{x.scenario}</td><td className={x.pnl >= 0 ? "pos" : "neg"}>{num(x.pnl)}</td><td>{num(x.pnl_pct_capital, 2)}%</td><td className="small">{x.assumption}</td></tr>)}</tbody>
      </table>
      <p className="small muted">{p.assumptions}.</p>
      {o.why && <p className="small"><b>Supporting:</b> {o.why.join(", ")}</p>}
      {o.risks && <p className="small"><b>Main risks:</b> {o.risks.join("; ")}</p>}
      <p className="small"><b>Invalidated if:</b> {p.invalidation.join("; ")}</p>
      {o.history?.best_engine && <p className="small muted">Backtested evidence: {o.history.best_engine} n={o.history.n_trades}, win {pct(o.history.win_rate, 0)}, expectancy {num(o.history.expectancy_r, 2)}R ({o.history.window?.join(" → ")}). Past rule performance ≠ future profit.</p>}
    </Card>
  );
}

export function OpportunitiesPage() {
  const { data: s, error } = useLatest();
  const [prof, setProf] = useState("swing");
  const [grp, setGrp] = useState("All");
  const o = s?.opportunities?.[prof];
  const items: Json[] = (o?.items ?? []).filter((x: Json) => grp === "All" || x.group === grp);
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <div className="wide"><DataBanner s={s} /></div>
      <Card title="Opportunity discovery" wide right={<span className="ctl"><ProfilePicker value={prof} onChange={setProf} /><GroupPicker value={grp} onChange={setGrp} /></span>}>
        <p className="small muted">Criteria: {o?.criteria}. Figures are <b>historical</b> (prices, volatility), <b>backtested</b> (rule statistics) or <b>hypothetical</b> (scenarios) — never forecasts or promises. Position size assumes 1% of a 100,000 account at risk.</p>
        {(!items.length) && <div className="nothing">NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED<span>Capital preservation comes first: no instrument currently meets every criterion for this profile{grp !== "All" ? ` in ${grp}` : ""}.</span></div>}
      </Card>
      {items.map((x) => <PlanCard key={x.id} o={x} />)}
    </div>
  );
}

/* ============================================================ 8. INTERACTIVE CHARTING */
export function ChartsPage() {
  const { data: s } = useLatest();
  const [id, setId] = useState("EURUSD");
  const [q, setQ] = useState("");
  const list: Json[] = s?.instruments ?? [];
  const universe = list.length ? list : [{ id: "EURUSD", name: "EUR/USD", group: "Forex" }];
  const filtered = universe.filter((i) => !q || `${i.id} ${i.name}`.toLowerCase().includes(q.toLowerCase())).slice(0, 60);
  const inst = list.find((i) => i.id === id);
  return (
    <div className="grid">
      <Card title="Interactive charting" wide right={<span className="ctl">
        <input className="search" placeholder="Search instrument…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={id} onChange={(e) => setId(e.target.value)}>{GROUPS.map((g) => <optgroup key={g} label={g}>{filtered.filter((i) => i.group === g).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.id})</option>)}</optgroup>)}</select></span>}>
        <ChartPro key={id} id={id} plan={inst?.plans?.swing ? { entry: inst.plans.swing.entry, stop: inst.plans.swing.stop, target: inst.plans.swing.target, label: "swing plan" } : null} />
        <p className="small muted">Candles are real provider bars; gaps (weekends, holidays, missing prints) are shown as gaps, never filled. Entry/stop/target lines come from the swing opportunity engine and are hypothetical.</p>
      </Card>
    </div>
  );
}

/* ============================================================ 10. QUANTITATIVE RESEARCH */
export function ResearchPage() {
  const { data, error } = useData<Json>("research.json", 3_600_000);
  const st: Json[] = data?.studies ?? [];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Strategy backtests & validation" wide right={<span className="muted small">{data?.label}</span>}>
        <Table rows={st} cols={[
          { key: "strategy_id", label: "Strategy" }, { key: "decision", label: "Decision", render: (r) => <Badge tone={r.decision === "REJECT" ? "neg" : r.decision?.startsWith("CANDIDATE") ? "pos" : "warn"}>{r.decision}</Badge> },
          { key: "is", label: "IS Sharpe", render: (r) => num(r.in_sample?.sharpe) }, { key: "oos", label: "OOS Sharpe", render: (r) => num(r.out_of_sample?.sharpe) },
          { key: "ret", label: "OOS return", render: (r) => pct(r.out_of_sample?.total_return) }, { key: "dd", label: "OOS max DD", render: (r) => pct(r.out_of_sample?.max_drawdown) },
          { key: "n", label: "OOS trades", render: (r) => r.out_of_sample?.n_trades ?? "—" }, { key: "wf", label: "WF + folds", render: (r) => pct(r.walk_forward?.pct_positive_folds, 0) },
          { key: "pbo", label: "PBO", render: (r) => num(r.overfitting?.pbo) }, { key: "dsr", label: "DSR", render: (r) => num(r.overfitting?.dsr) },
          { key: "x2", label: "Sharpe @2× spread", render: (r) => num(r.robustness?.spread_x2?.sharpe) },
        ]} empty="No research export yet" />
        <p className="small muted">Backtested on the account owner's daily FX data (2021–2026) with assumed spreads. Reports with hypotheses, formulas and walk-forward folds: reports/research in the repository.</p>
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

/* ============================================================ 11. PORTFOLIO & RISK */
export function PortfolioRiskPage() {
  const { data, error } = useData<Json>("simulation.json", 3_600_000);
  const { data: s } = useLatest();
  const r = data?.risk?.risk_snapshot ?? {};
  const v = r.var ?? {};
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Portfolio & risk (latest simulated book)" wide right={<span className="small muted">{data?.label}</span>}>
        <div className="stats">
          <Stat label="Risk state" value={<Badge tone={r.state === "NORMAL" ? "pos" : "warn"}>{r.state ?? "—"}</Badge>} />
          <Stat label="Equity" value={num(r.equity)} /><Stat label="Drawdown" value={`${num(r.drawdown_pct)}%`} tone="neg" />
          <Stat label="Gross exposure" value={num(r.gross_exposure, 0)} /><Stat label="VaR 99% (hist)" value={num(v.historical?.var, 0)} />
          <Stat label="CVaR 99% (hist)" value={num(v.historical?.cvar, 0)} /><Stat label="VaR 99% (MC)" value={num(v.monte_carlo?.var, 0)} />
          <Stat label="Live trading" value={<Badge tone="muted">disabled</Badge>} />
        </div>
        <p className="small muted">The risk engine runs with the execution simulator (local engine / scheduled simulation). Real-money trading is disabled and needs separate explicit authorisation.</p>
      </Card>
      <Card title="Currency exposure (simulated)"><Bars data={r.currency_exposure ?? {}} /></Card>
      <Card title="Scenario shocks (hypothetical)"><Bars data={r.scenarios ?? {}} /></Card>
      <Card title="Cross-market correlation (60 days, ranked universe)" wide>
        {s?.correlation ? <Heatmap labels={s.correlation.ids.slice(0, 24)} matrix={s.correlation.matrix.slice(0, 24).map((row: (number | null)[]) => row.slice(0, 24).map((x) => x ?? 0))} /> : <p className="empty">No data</p>}
      </Card>
    </div>
  );
}

/* ============================================================ 12. HISTORICAL PERFORMANCE & ARCHIVE */
export function HistoryPage() {
  const idx = useData<Json>("snapshots/index.json", 600_000);
  const hist = useData<Json>("rank_history.json", 600_000);
  const sim = useData<Json>("simulation.json", 3_600_000);
  const { data: s } = useLatest();
  const dates: string[] = idx.data?.dates ?? [];
  const [day, setDay] = useState<string>("");
  const [prof, setProf] = useState("swing");
  const [who, setWho] = useState("EURUSD");
  const past = useData<Json>(day ? `snapshots/${day}.json` : null, 3_600_000);
  const series = Object.entries(hist.data?.days ?? {}).sort().map(([d, v]) => ({ time: Date.parse(d) / 1000, value: (v as Json)[prof]?.[who]?.[1] })).filter((p) => p.value != null);
  const perf = sim.data?.performance ?? {};
  const [period, setPeriod] = useState("weekly");
  const sum = s?.summaries?.[period] ?? {};
  return (
    <div className="grid">
      <Card title="Ranking archive (never overwritten)" wide right={<span className="ctl"><ProfilePicker value={prof} onChange={setProf} />
        <select value={day} onChange={(e) => setDay(e.target.value)}><option value="">choose a date…</option>{[...dates].reverse().map((d) => <option key={d}>{d}</option>)}</select></span>}>
        <p className="small muted">{dates.length} daily snapshots archived{dates.length ? ` (${dates[0]} → ${dates[dates.length - 1]})` : ""}.</p>
        {past.data && <Table rows={past.data.global_ranking?.[prof] ?? []} max={30} cols={[{ key: "rank", label: "#" }, { key: "name", label: "Instrument" }, { key: "group", label: "Market" },
          { key: "direction", label: "Direction", render: (r) => <Badge tone={dirTone(r.direction)}>{dirLabel(r.direction)}</Badge> }, { key: "score", label: "Score", render: (r) => num(r.score, 1) }]} />}
      </Card>
      <Card title="Score history for one instrument" right={<select value={who} onChange={(e) => setWho(e.target.value)}>{(s?.instruments ?? []).map((i: Json) => <option key={i.id} value={i.id}>{i.id}</option>)}</select>}>
        {series.length > 1 ? <LineChart points={series as { time: number; value: number }[]} height={220} /> : <p className="muted">History grows by one point per scan day.</p>}
      </Card>
      <Card title="Market summary" right={<div className="seg">{["daily", "weekly", "monthly"].map((p) => <button key={p} className={p === period ? "on" : ""} onClick={() => setPeriod(p)}>{p}</button>)}</div>}>
        <Bars data={Object.fromEntries(Object.entries(sum.by_group ?? {}).map(([g, v]) => [g, ((v as Json).avg_change ?? 0) * 100]))} unit="%" />
        <p className="small">Best: {(sum.top_gainers ?? []).slice(0, 3).map((x: Json) => `${x.id} ${pct(x[sum.change_key])}`).join(", ")} · Worst: {(sum.top_losers ?? []).slice(0, 3).map((x: Json) => `${x.id} ${pct(x[sum.change_key])}`).join(", ")}</p>
      </Card>
      <Card title="Simulated trading performance (historical replay)" wide right={<span className="small muted">{sim.data?.label}</span>}>
        <div className="stats">
          <Stat label="Total return" value={pct(perf.metrics?.total_return)} /><Stat label="Sharpe" value={num(perf.metrics?.sharpe)} />
          <Stat label="Max DD" value={pct(perf.metrics?.max_drawdown)} tone="neg" /><Stat label="Trades" value={perf.metrics?.n_trades ?? "—"} />
          <Stat label="Win rate" value={pct(perf.metrics?.win_rate, 0)} /><Stat label="Profit factor" value={num(perf.metrics?.profit_factor)} />
        </div>
        <Bars data={perf.pnl_monthly ?? {}} />
        <p className="small muted">Simulation on historical data ({perf.start} → {perf.end}); not real trading results.</p>
      </Card>
    </div>
  );
}
