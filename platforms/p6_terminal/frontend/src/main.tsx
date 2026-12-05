import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { api, connectWs, type Json } from "./api";
import { Badge, toneFor } from "./components";
import * as Local from "./pages";
import { ChartsPage, HistoryPage, InstrumentPage, MarketPage, OpportunitiesPage, OverviewPage, PortfolioRiskPage, RankingPage, ResearchPage } from "./pagesMulti";
import "./styles.css";

// 12 dashboards (multi-asset terminal) - works on Vercel and locally
const NAV: [string, string, string][] = [
  ["/", "Overview", "1"],
  ["/ranking", "Global Ranking", "2"],
  ["/market/Forex", "Forex", "3"],
  ["/market/Stocks", "Stocks", "4"],
  ["/market/Indices", "Indices", "5"],
  ["/market/Commodities", "Commodities", "6"],
  ["/market/Futures", "Futures", "7"],
  ["/charts", "Charts", "8"],
  ["/opportunities", "Opportunities", "9"],
  ["/research", "Research", "10"],
  ["/portfolio", "Portfolio & Risk", "11"],
  ["/history", "History", "12"],
];
// local engine pages (FastAPI backend: live simulation, OMS, risk engine) - shown only when present
const LOCAL: [string, string][] = [
  ["/local/market", "FX intelligence"],
  ["/local/signals", "Signals"],
  ["/local/execution", "Execution"],
  ["/local/performance", "Performance"],
  ["/local/risk", "Risk engine"],
  ["/local/lab", "Strategy lab"],
  ["/local/system", "System"],
];

function App() {
  const [local, setLocal] = useState<Json | null>(null);
  const [live, setLive] = useState<Json[]>([]);
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    api.get<Json>("/api/system").then((s) => setLocal(s)).catch(() => setLocal(null));
  }, []);
  useEffect(() => {
    if (!local) return;
    return connectWs((topic, data) => setLive((l) => [{ topic, summary: `${data.symbol ?? ""} ${data.direction ?? data.type ?? data.status ?? ""}` }, ...l].slice(0, 50)));
  }, [local]);
  return (
    <BrowserRouter>
      <div className="shell">
        <aside className={menu ? "open" : ""}>
          <div className="brand">
            <span className="logo">◆</span> QuantForge
            <button className="burger" onClick={() => setMenu(!menu)} aria-label="menu">☰</button>
          </div>
          <nav onClick={() => setMenu(false)}>
            {NAV.map(([to, label, n]) => (
              <NavLink key={to} to={to} end={to === "/"}><span className="navnum">{n}</span>{label}</NavLink>
            ))}
            {local && <div className="navgroup">Local engine</div>}
            {local && LOCAL.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}
          </nav>
          <div className="side-foot">
            <div>Mode <Badge tone="warn">{local ? local.mode : "ANALYSIS"}</Badge></div>
            {local && <div>Risk <Badge tone={toneFor(local.components?.risk_engine?.status)}>{local.components?.risk_engine?.status}</Badge></div>}
            <div className="muted small">Analysis & simulation only. Real-money trading disabled. Data delayed; not investment advice.</div>
          </div>
        </aside>
        <nav className="mobilebar">
          {NAV.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}
        </nav>
        <main>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/ranking" element={<RankingPage />} />
            <Route path="/market/:group" element={<MarketPage />} />
            <Route path="/charts" element={<ChartsPage />} />
            <Route path="/opportunities" element={<OpportunitiesPage />} />
            <Route path="/research" element={<ResearchPage />} />
            <Route path="/portfolio" element={<PortfolioRiskPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/instrument/:id" element={<InstrumentPage />} />
            <Route path="/local/market" element={<Local.MarketPage />} />
            <Route path="/local/signals" element={<Local.SignalsPage />} />
            <Route path="/local/execution" element={<Local.ExecutionPage />} />
            <Route path="/local/performance" element={<Local.PerformancePage />} />
            <Route path="/local/risk" element={<Local.RiskPage />} />
            <Route path="/local/lab" element={<Local.LabPage />} />
            <Route path="/local/system" element={<Local.SystemPage live={live} />} />
            <Route path="*" element={<OverviewPage />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
