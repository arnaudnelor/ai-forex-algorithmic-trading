import { useEffect, useState } from "react";
import { api, type Json } from "./api";
import { Badge, Bars, Card, CandleChart, ErrorNote, Heatmap, LineChart, Stat, Table, fmt, toneFor, usePoll } from "./components";

/* ---------------------------------------------------------------- 1. Market intelligence */
export function MarketPage() {
  const { data, error } = usePoll<Json>("/api/market", 10000);
  const [sym, setSym] = useState("EURUSD");
  const bars = usePoll<Json[]>(`/api/market/bars/${sym}?limit=400`, 30000);
  const pairs: Json[] = data?.pairs ?? [];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Currency pairs" wide right={<span className="muted">as of {fmt.ts(data?.as_of)} · session now: <b>{data?.session_now}</b></span>}>
        <Table rows={pairs} cols={[
          { key: "symbol", label: "Pair", render: (r) => <button className="link" onClick={() => setSym(r.symbol)}>{r.symbol}</button> },
          { key: "close", label: "Last", render: (r) => fmt.px(r.close) },
          { key: "bid", label: "Bid", render: (r) => fmt.px(r.bid) },
          { key: "ask", label: "Ask", render: (r) => fmt.px(r.ask) },
          { key: "spread_pips", label: "Spread (pips)", render: (r) => <>{fmt.num(r.spread_pips, 1)} <Badge tone={r.spread_source === "measured" ? "pos" : "muted"}>{r.spread_source}</Badge></> },
          { key: "change_pct", label: "Chg", render: (r) => <span className={r.change_pct >= 0 ? "pos" : "neg"}>{fmt.num(r.change_pct, 2)}%</span> },
          { key: "atr", label: "ATR (pips)", render: (r) => fmt.num(r.volatility?.atr_pips, 1) },
          { key: "vol", label: "Vol pct", render: (r) => fmt.pct(r.volatility?.atr_percentile, 0) },
          { key: "rv", label: "Realised vol", render: (r) => fmt.pct(r.volatility?.realized_vol_annual, 1) },
          { key: "regime", label: "Regime", render: (r) => <Badge tone={toneFor(r.regime?.regime)}>{r.regime?.regime}</Badge> },
        ]} />
      </Card>
      <Card title={`${sym} price`} wide>
        <CandleChart bars={bars.data ?? []} />
      </Card>
      <Card title="Currency strength (20 bars)">
        <Bars data={Object.fromEntries((data?.currency_strength ?? []).map((c: Json) => [c.currency, c.strength_pct]))} unit="%" />
      </Card>
      <Card title="Correlation (60 bars)">
        <Heatmap labels={data?.correlation?.symbols ?? []} matrix={data?.correlation?.matrix ?? []} />
      </Card>
      <Card title="Economic calendar (next 48h)">
        <Table rows={data?.economic_events ?? []} empty="No events loaded - run `qmarket calendar-ff` or import a CSV" cols={[
          { key: "ts", label: "Time (UTC)", render: (r) => fmt.ts(r.ts) },
          { key: "currency", label: "Ccy" },
          { key: "title", label: "Event" },
          { key: "impact", label: "Impact", render: (r) => <Badge tone={r.impact === "HIGH" ? "neg" : "muted"}>{r.impact}</Badge> },
        ]} />
      </Card>
      <Card title="Data quality">
        <Table rows={data?.data_quality ?? []} cols={[
          { key: "symbol", label: "Pair" },
          { key: "source", label: "Source" },
          { key: "score", label: "Score", render: (r) => fmt.num(r.score, 2) },
          { key: "passed", label: "Status", render: (r) => <Badge tone={r.passed ? "pos" : "neg"}>{r.passed ? "PASS" : "FAIL"}</Badge> },
          { key: "rebuilt", label: "Repairs", render: (r) => Object.entries(r.report?.cleaning ?? {}).filter(([, v]) => v && v !== 0 && typeof v !== "object").map(([k, v]) => `${k}:${v}`).join(" ") },
        ]} />
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 2. Signals */
export function SignalsPage() {
  const { data, error } = usePoll<Json>("/api/signals", 5000);
  const latest: Json[] = data?.latest_ranked ?? [];
  const hist: Json[] = data?.history ?? [];
  const [sel, setSel] = useState<Json | null>(null);
  const sigCols = [
    { key: "rank", label: "#" },
    { key: "symbol", label: "Pair" },
    { key: "direction", label: "Signal", render: (r: Json) => <Badge tone={toneFor(r.direction)}>{r.direction}</Badge> },
    { key: "grade", label: "Grade", render: (r: Json) => <Badge tone={toneFor(r.grade)}>{r.grade}</Badge> },
    { key: "entry", label: "Entry", render: (r: Json) => fmt.px(r.entry) },
    { key: "stop_loss", label: "Stop", render: (r: Json) => fmt.px(r.stop_loss) },
    { key: "take_profit", label: "Target", render: (r: Json) => fmt.px(r.take_profit) },
    { key: "risk_reward", label: "R:R", render: (r: Json) => fmt.num(r.risk_reward, 2) },
    { key: "confidence_score", label: "Score*", render: (r: Json) => fmt.num(r.confidence_score, 0) },
    { key: "emp", label: "OOS win% (n)", render: (r: Json) => (r.direction === "WAIT" ? "—" : r.empirical_sample_size ? `${fmt.pct(r.empirical_win_rate, 0)} (${r.empirical_sample_size})` : "unvalidated") },
    { key: "strategy_id", label: "Engine" },
    { key: "regime", label: "Regime" },
    { key: "why", label: "", render: (r: Json) => <button className="link" onClick={() => setSel(r)}>explain</button> },
  ];
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Latest signal per pair (ranked)" wide right={<span className="muted">*heuristic agreement score - not a probability</span>}>
        <Table rows={latest} cols={sigCols} empty="No signals yet - start a simulation (System page) or a paper session" />
      </Card>
      {sel && (
        <Card title={`Explanation · ${sel.symbol} ${sel.direction}`} wide right={<button className="link" onClick={() => setSel(null)}>close</button>}>
          <p className="expl">{sel.explanation}</p>
          {sel.no_trade_reasons?.length > 0 && <ul>{sel.no_trade_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>}
          <pre className="json">{JSON.stringify(sel.justification, null, 2)}</pre>
          <p className="muted">Expires {fmt.ts(sel.expires_at)} · spread {sel.spread_pips} pips · session {sel.session}</p>
        </Card>
      )}
      <Card title="Signal history" wide>
        <Table rows={hist.filter((s) => s.direction !== "WAIT")} max={100} empty="No BUY/SELL signals in history" cols={[
          { key: "ts", label: "Time", render: (r) => fmt.ts(r.ts) }, ...sigCols.slice(1, 9), { key: "strategy_id", label: "Engine" },
        ]} />
      </Card>
      <Card title="Engine validation statistics (out-of-sample calibration)" wide>
        <Table rows={data?.engine_stats ?? []} cols={[
          { key: "strategy_id", label: "Engine" }, { key: "symbol", label: "Pair" }, { key: "timeframe", label: "TF" },
          { key: "n_trades", label: "n" }, { key: "win_rate", label: "Win%", render: (r) => fmt.pct(r.win_rate, 0) },
          { key: "win_rate_ci_low", label: "Win% CI low", render: (r) => fmt.pct(r.win_rate_ci_low, 0) },
          { key: "expectancy_r", label: "Exp (R)", render: (r) => <span className={r.expectancy_r > 0 ? "pos" : "neg"}>{fmt.num(r.expectancy_r, 2)}</span> },
          { key: "validated", label: "Validated", render: (r) => <Badge tone={r.validated ? "pos" : "muted"}>{r.validated ? "yes" : "no"}</Badge> },
        ]} />
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 3. Execution */
export function ExecutionPage() {
  const { data, error } = usePoll<Json>("/api/execution", 5000);
  const rep = data?.report ?? {};
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Account" wide>
        <div className="stats">
          <Stat label="Mode" value={<Badge tone="warn">{data?.mode}</Badge>} />
          <Stat label="Equity" value={fmt.num(data?.account?.equity)} />
          <Stat label="Balance" value={fmt.num(data?.account?.balance)} />
          <Stat label="Open positions" value={data?.positions?.length ?? 0} />
          <Stat label="Orders" value={rep.orders ?? 0} />
          <Stat label="Fills" value={rep.fills ?? 0} />
          <Stat label="Commission" value={fmt.num(rep.commission_total)} />
          <Stat label="Spread cost" value={fmt.num(rep.spread_cost_total)} />
        </div>
      </Card>
      <Card title="Open positions" wide>
        <Table rows={data?.positions ?? []} empty="Flat" cols={[
          { key: "symbol", label: "Pair" }, { key: "strategy_id", label: "Strategy" },
          { key: "units", label: "Units", render: (r) => <span className={r.units > 0 ? "pos" : "neg"}>{fmt.num(r.units, 0)}</span> },
          { key: "avg_price", label: "Avg price", render: (r) => fmt.px(r.avg_price) }, { key: "stop_loss", label: "Stop", render: (r) => fmt.px(r.stop_loss) },
          { key: "take_profit", label: "Target", render: (r) => fmt.px(r.take_profit) }, { key: "unrealized_pnl", label: "Unrealised", render: (r) => fmt.num(r.unrealized_pnl) },
          { key: "opened_at", label: "Opened", render: (r) => fmt.ts(r.opened_at) },
        ]} />
      </Card>
      <Card title="Pending orders">
        <Table rows={data?.pending_orders ?? []} empty="None" cols={[{ key: "symbol", label: "Pair" }, { key: "side", label: "Side" }, { key: "units", label: "Units" }, { key: "order_type", label: "Type" }]} />
      </Card>
      <Card title="Average slippage (pips)">
        <Bars data={rep.slippage_pips_avg ?? {}} />
      </Card>
      <Card title="Executed fills" wide>
        <Table rows={data?.fills ?? []} max={100} cols={[
          { key: "ts", label: "Time", render: (r) => fmt.ts(r.ts) }, { key: "symbol", label: "Pair" },
          { key: "side", label: "Side", render: (r) => <Badge tone={toneFor(r.side)}>{r.side}</Badge> }, { key: "units", label: "Units", render: (r) => fmt.num(r.units, 0) },
          { key: "price", label: "Price", render: (r) => fmt.px(r.price) }, { key: "reason", label: "Reason", render: (r) => <Badge tone={toneFor(r.reason)}>{r.reason}</Badge> },
          { key: "slippage_pips", label: "Slip", render: (r) => fmt.num(r.slippage_pips, 2) }, { key: "commission", label: "Comm", render: (r) => fmt.num(r.commission) },
          { key: "spread_cost", label: "Spread $", render: (r) => fmt.num(r.spread_cost) },
        ]} />
      </Card>
      <Card title="Trading history (closed trades)" wide>
        <Table rows={[...(data?.trades ?? [])].reverse()} max={100} cols={[
          { key: "closed_at", label: "Closed", render: (r) => fmt.ts(r.closed_at) }, { key: "symbol", label: "Pair" }, { key: "strategy_id", label: "Strategy" },
          { key: "side", label: "Side", render: (r) => <Badge tone={toneFor(r.side)}>{r.side}</Badge> }, { key: "entry_price", label: "Entry", render: (r) => fmt.px(r.entry_price) },
          { key: "exit_price", label: "Exit", render: (r) => fmt.px(r.exit_price) }, { key: "exit_reason", label: "Exit", render: (r) => <Badge tone={toneFor(r.exit_reason)}>{r.exit_reason}</Badge> },
          { key: "net_pnl", label: "Net P&L", render: (r) => <span className={r.net_pnl >= 0 ? "pos" : "neg"}>{fmt.num(r.net_pnl)}</span> },
          { key: "r_multiple", label: "R", render: (r) => fmt.num(r.r_multiple, 2) },
        ]} />
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 4. Performance */
export function PerformancePage() {
  const { data, error } = usePoll<Json>("/api/performance", 10000);
  const m = data?.metrics ?? {};
  return (
    <div className="grid">
      <ErrorNote error={error} />
      {data?.note && <div className="note">{data.note}</div>}
      <Card title="Key metrics (simulation / paper)" wide>
        <div className="stats">
          <Stat label="Total return" value={fmt.pct(m.total_return)} tone={m.total_return >= 0 ? "pos" : "neg"} />
          <Stat label="Sharpe" value={fmt.num(m.sharpe)} />
          <Stat label="Sortino" value={fmt.num(m.sortino)} />
          <Stat label="Max drawdown" value={fmt.pct(m.max_drawdown)} tone="neg" />
          <Stat label="Profit factor" value={fmt.num(m.profit_factor)} />
          <Stat label="Win rate" value={fmt.pct(m.win_rate, 1)} />
          <Stat label="Expectancy / trade" value={fmt.num(m.expectancy)} />
          <Stat label="Trades" value={m.n_trades ?? 0} />
        </div>
      </Card>
      <Card title="Equity curve" wide>
        <LineChart points={data?.equity ?? []} />
      </Card>
      <Card title="Daily P&L (last 60)"><Bars data={data?.pnl_daily ?? {}} /></Card>
      <Card title="Weekly P&L"><Bars data={data?.pnl_weekly ?? {}} /></Card>
      <Card title="Monthly P&L"><Bars data={data?.pnl_monthly ?? {}} /></Card>
      <Card title="By strategy">
        <Table rows={Object.entries(data?.by_strategy ?? {}).map(([k, v]) => ({ strategy: k, ...(v as Json) }))} cols={[
          { key: "strategy", label: "Strategy" }, { key: "trades", label: "Trades" },
          { key: "wins", label: "Win%", render: (r) => fmt.pct(r.wins / r.trades, 0) },
          { key: "net_pnl", label: "Net P&L", render: (r) => <span className={r.net_pnl >= 0 ? "pos" : "neg"}>{fmt.num(r.net_pnl)}</span> },
        ]} />
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 5. Risk */
export function RiskPage() {
  const { data, error, reload } = usePoll<Json>("/api/risk", 5000);
  const [busy, setBusy] = useState(false);
  const L = data?.limits ?? {};
  const stop = async () => {
    if (!window.confirm("EMERGENCY STOP: block all entries and cancel pending orders. Positions are kept with their stops. Continue?")) return;
    setBusy(true);
    await api.post("/api/risk/emergency-stop", { reason: "terminal emergency stop", flatten: false }).catch(() => null);
    setBusy(false);
    reload();
  };
  const reset = async () => {
    const op = window.prompt("Operator name to reset risk state to NORMAL:");
    if (!op) return;
    await api.post("/api/risk/reset", { operator: op, reason: "reviewed in terminal" }).catch(() => null);
    reload();
  };
  const v = data?.var ?? {};
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Risk state" wide right={<span><button className="danger" disabled={busy} onClick={stop}>EMERGENCY STOP</button> <button onClick={reset}>Reset…</button></span>}>
        <div className="stats">
          <Stat label="State" value={<Badge tone={toneFor(data?.state)}>{data?.state}</Badge>} />
          <Stat label="Equity" value={fmt.num(data?.equity)} />
          <Stat label="Daily P&L" value={`${fmt.num(data?.daily_pnl_pct)}% / -${L.max_daily_loss_pct}%`} tone={data?.daily_pnl_pct < 0 ? "neg" : "pos"} />
          <Stat label="Drawdown" value={`${fmt.num(data?.drawdown_pct)}% / -${L.max_drawdown_pct}%`} tone="neg" />
          <Stat label="Gross exposure" value={fmt.num(data?.gross_exposure, 0)} />
          <Stat label="VaR 99% (hist)" value={fmt.num(v.historical?.var, 0)} />
          <Stat label="CVaR 99% (hist)" value={fmt.num(v.historical?.cvar, 0)} />
          <Stat label="VaR 99% (MC t)" value={fmt.num(v.monte_carlo?.var, 0)} />
        </div>
        {data?.state_reason && <p className="muted">Reason: {data.state_reason}</p>}
      </Card>
      <Card title="Currency exposure"><Bars data={data?.currency_exposure ?? {}} /></Card>
      <Card title="Position-level exposure"><Bars data={data?.net_exposure_by_symbol ?? {}} /></Card>
      <Card title="Scenario shocks (hypothetical)"><Bars data={data?.scenarios ?? {}} /></Card>
      <Card title="Worst historical windows applied to current book">
        <Table rows={data?.historical_stress ?? []} empty="Flat book" cols={[{ key: "window_days", label: "Days" }, { key: "end", label: "Ending" }, { key: "pnl", label: "P&L", render: (r) => <span className="neg">{fmt.num(r.pnl)}</span> }]} />
      </Card>
      <Card title="Correlations of held pairs (120 bars)">
        {data?.correlation ? <Heatmap labels={Object.keys(data.correlation)} matrix={Object.keys(data.correlation).map((a) => Object.keys(data.correlation).map((b) => data.correlation[a][b]))} /> : <p className="empty">Flat book</p>}
      </Card>
      <Card title="Risk alerts & incidents" wide>
        <Table rows={data?.incidents_db ?? []} empty="No incidents" cols={[
          { key: "ts", label: "Time", render: (r) => fmt.ts(r.ts) }, { key: "severity", label: "Sev", render: (r) => <Badge tone={toneFor(r.severity)}>{r.severity}</Badge> },
          { key: "limit_name", label: "Limit" }, { key: "value", label: "Value", render: (r) => fmt.num(r.value) }, { key: "limit_value", label: "Limit", render: (r) => fmt.num(r.limit_value) },
          { key: "action", label: "Procedure executed" },
        ]} />
      </Card>
      <Card title="Configured limits" wide>
        <div className="kv">{Object.entries(L).filter(([, x]) => typeof x !== "object").map(([k, x]) => <div key={k}><span>{k}</span><b>{String(x)}</b></div>)}</div>
        <p className="muted">Fingerprint {data?.limits_fingerprint?.slice(0, 16)}… (live authorisation is pinned to this)</p>
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 6. Strategy lab */
export function LabPage() {
  const { data, error, reload } = usePoll<Json>("/api/lab", 30000);
  const [running, setRunning] = useState<string | null>(null);
  const [spec, setSpec] = useState<Json | null>(null);
  const run = async (id: string) => {
    setRunning(id);
    await api.post("/api/lab/study", { strategy_id: id, walk_forward: false }).catch(() => null);
    setRunning(null);
    reload();
  };
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Backtest & validation results (latest per strategy)" wide right={<span className="muted">OOS = out-of-sample; costs included</span>}>
        <Table rows={data?.studies ?? []} cols={[
          { key: "strategy_id", label: "Strategy", render: (r) => <button className="link" onClick={() => setSpec((data?.strategies ?? []).find((s: Json) => s.id === r.strategy_id))}>{r.strategy_id}</button> },
          { key: "decision", label: "Decision", render: (r) => <Badge tone={toneFor(r.decision)}>{r.decision}</Badge> },
          { key: "is", label: "IS Sharpe", render: (r) => fmt.num(r.in_sample?.sharpe) },
          { key: "oos", label: "OOS Sharpe", render: (r) => fmt.num(r.out_of_sample?.sharpe) },
          { key: "ret", label: "OOS return", render: (r) => fmt.pct(r.out_of_sample?.total_return) },
          { key: "dd", label: "OOS max DD", render: (r) => fmt.pct(r.out_of_sample?.max_drawdown) },
          { key: "n", label: "OOS trades", render: (r) => r.out_of_sample?.n_trades },
          { key: "wf", label: "WF +folds", render: (r) => fmt.pct(r.walk_forward?.pct_positive_folds, 0) },
          { key: "pbo", label: "PBO", render: (r) => fmt.num(r.overfitting?.pbo) },
          { key: "dsr", label: "DSR", render: (r) => fmt.num(r.overfitting?.dsr) },
          { key: "x2", label: "Sharpe @2x spread", render: (r) => fmt.num(r.robustness?.spread_x2?.sharpe) },
          { key: "src", label: "Data", render: (r) => r.data_source },
          { key: "run", label: "", render: (r) => <button disabled={!!running} onClick={() => run(r.strategy_id)}>{running === r.strategy_id ? "running…" : "re-run"}</button> },
        ]} empty="No studies yet - run scripts/run_research.py" />
      </Card>
      {spec && (
        <Card title={`${spec.spec?.name}`} wide right={<button className="link" onClick={() => setSpec(null)}>close</button>}>
          <div className="spec">
            {["hypothesis", "formulation", "entry", "exit", "stop_loss", "position_sizing", "cost_assumptions", "data_requirements"].map((k) => (
              <p key={k}><b>{k.replace("_", " ")}:</b> {spec.spec?.[k]}</p>
            ))}
            <p><b>default params:</b> <code>{JSON.stringify(spec.default_params)}</code></p>
            <p><b>optimisation grid:</b> <code>{JSON.stringify(spec.param_grid)}</code></p>
          </div>
        </Card>
      )}
      <Card title="Strategy ranking engine" wide>
        <Table rows={data?.ranking ?? []} cols={[
          { key: "rank", label: "#" }, { key: "strategy", label: "Strategy" }, { key: "score", label: "Score", render: (r) => fmt.num(r.score) },
          { key: "decision", label: "Decision", render: (r) => <Badge tone={toneFor(r.decision)}>{r.decision}</Badge> },
          { key: "oos_sharpe", label: "OOS Sharpe", render: (r) => fmt.num(r.oos_sharpe) }, { key: "best_regime", label: "Works in" }, { key: "worst_regime", label: "Fails in" },
          { key: "cost_sensitivity_sharpe_drop_2x", label: "Cost sensitivity", render: (r) => fmt.num(r.cost_sensitivity_sharpe_drop_2x) },
        ]} />
      </Card>
      <Card title="Available strategies" wide>
        <Table rows={data?.strategies ?? []} cols={[
          { key: "id", label: "Id" }, { key: "kind", label: "Engine" }, { key: "family", label: "Family", render: (r) => r.spec?.family },
          { key: "tf", label: "Timeframes", render: (r) => (r.spec?.timeframes ?? []).join(", ") }, { key: "hyp", label: "Hypothesis", render: (r) => <span className="clip">{r.spec?.hypothesis}</span> },
        ]} />
      </Card>
    </div>
  );
}

/* ---------------------------------------------------------------- 7. System monitoring */
export function SystemPage({ live }: { live: Json[] }) {
  const { data, error, reload } = usePoll<Json>("/api/system", 4000);
  const comps: Json = data?.components ?? {};
  const [msg, setMsg] = useState<string | null>(null);
  const replay = async () => {
    const r = await api.post<Json>("/api/simulation/replay").catch((e) => ({ error: String(e.message) }));
    setMsg(r.error ? r.error : "Simulation started");
    reload();
  };
  const stop = async () => {
    if (!window.confirm("EMERGENCY SHUTDOWN of the execution engine?")) return;
    await api.post("/api/risk/emergency-stop", { reason: "system page", flatten: false });
    reload();
  };
  useEffect(() => {
    if (msg) {
      const t = setTimeout(() => setMsg(null), 4000);
      return () => clearTimeout(t);
    }
  }, [msg]);
  return (
    <div className="grid">
      <ErrorNote error={error} />
      <Card title="Components" wide right={<span><button onClick={replay}>Run historical simulation</button> <button className="danger" onClick={stop}>Emergency shutdown</button></span>}>
        {msg && <div className="note">{msg}</div>}
        <div className="components">
          {Object.entries(comps).map(([k, v]) => (
            <div className="comp" key={k}>
              <div className="comp-head"><b>{k.replace("_", " ")}</b><Badge tone={toneFor((v as Json).status)}>{String((v as Json).status ?? ((v as Json).enabled ? "ENABLED" : "—"))}</Badge></div>
              <pre className="json small">{JSON.stringify(v, null, 1)}</pre>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Simulation / robot" ><pre className="json">{JSON.stringify(data?.replay, null, 2)}</pre></Card>
      <Card title="Live event stream (WebSocket)">
        <Table rows={live} empty="Waiting for events…" cols={[{ key: "topic", label: "Topic" }, { key: "summary", label: "Event" }]} />
      </Card>
      <Card title="Audit trail (latest)" wide>
        <Table rows={data?.recent_audit ?? []} max={30} cols={[
          { key: "seq", label: "Seq" }, { key: "ts", label: "Time", render: (r) => fmt.ts(r.ts) }, { key: "event_type", label: "Event" },
          { key: "correlation_id", label: "Correlation" }, { key: "payload", label: "Payload", render: (r) => <span className="clip">{JSON.stringify(r.payload).slice(0, 140)}</span> },
        ]} />
      </Card>
      <Card title="System events & errors" wide>
        <Table rows={data?.system_events ?? []} empty="No system events" cols={[{ key: "ts", label: "Time", render: (r) => fmt.ts(r.ts) }, { key: "component", label: "Component" }, { key: "level", label: "Level" }, { key: "message", label: "Message" }]} />
      </Card>
    </div>
  );
}
