import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api, connectWs, type Json } from "./api";
import { Header } from "./Header";
import * as Local from "./pages";
import { ChartsPage, HistoryPage, InstrumentPage, MarketPage, OverviewPage, RankingPage, ResearchPage, RiskPage } from "./pagesMulti";
import { NewsPage } from "./pagesNews";
import { SettingsPage } from "./pagesSettings";
import { StoreProvider } from "./store";
import "./styles.css";

// One place per feature. Header (status, clock, notifications, settings) and this menu are
// rendered once by the layout; pages only render their own content.
const MENU: [string, [string, string, number][]][] = [
  ["Vue d'ensemble", [["/", "Tableau de bord général", 1], ["/ranking", "Classement des opportunités", 2]]],
  ["Marchés", [["/market/Forex", "Forex", 3], ["/market/Stocks", "Actions", 4], ["/market/Indices", "Indices", 5], ["/market/Commodities", "Matières premières", 6], ["/market/Futures", "Futures", 7], ["/market/Crypto", "Cryptomonnaies", 8]]],
  ["Analyse", [["/charts", "Graphiques avancés", 9], ["/news", "Actualités et événements", 10], ["/research", "Recherche quantitative", 11]]],
  ["Suivi", [["/risk", "Portefeuille et gestion du risque", 12], ["/history", "Historique et performances", 13]]],
  ["Système", [["/settings", "Paramètres", 14]]],
];
// local engine pages (FastAPI backend: live simulation, OMS, risk engine) - only when that backend answers
const LOCAL: [string, string][] = [
  ["/local/market", "Intelligence FX"], ["/local/signals", "Signaux"], ["/local/execution", "Exécution simulée"], ["/local/performance", "Performance"],
  ["/local/risk", "Moteur de risque"], ["/local/lab", "Laboratoire"], ["/local/system", "Système"],
];

function Layout() {
  const [local, setLocal] = useState<Json | null>(null);
  const [live, setLive] = useState<Json[]>([]);
  const [menu, setMenu] = useState(false);
  const loc = useLocation();
  useEffect(() => setMenu(false), [loc.pathname]);
  useEffect(() => {
    api.get<Json>("/api/system").then((s) => setLocal(s?.mode ? s : null)).catch(() => setLocal(null));
  }, []);
  useEffect(() => {
    if (!local) return;
    return connectWs((topic, data) => setLive((l) => [{ topic, summary: `${data.symbol ?? ""} ${data.direction ?? data.type ?? data.status ?? ""}` }, ...l].slice(0, 50)));
  }, [local]);
  return (
    <div className="app">
      <Header onMenu={() => setMenu(!menu)} />
      <div className="shell">
        <aside className={menu ? "open" : ""} aria-label="Menu principal">
          <nav>
            {MENU.map(([cat, items]) => (
              <div key={cat} className="navsec">
                <div className="navgroup">{cat}</div>
                {items.map(([to, label, n]) => <NavLink key={to} to={to} end={to === "/"}><span className="navnum">{n}</span>{label}</NavLink>)}
              </div>
            ))}
            {local && <div className="navsec"><div className="navgroup">Moteur local</div>{LOCAL.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}</div>}
          </nav>
          <div className="side-foot muted small">Analyse et simulation uniquement. Trading réel désactivé. Données différées, non officielles ; pas un conseil en investissement.</div>
        </aside>
        {menu && <div className="scrim" onClick={() => setMenu(false)} />}
        <main>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/ranking" element={<RankingPage />} />
            <Route path="/opportunities" element={<Navigate to="/ranking?view=sheets" replace />} />
            <Route path="/market/:group" element={<MarketPage />} />
            <Route path="/charts" element={<ChartsPage />} />
            <Route path="/news" element={<NewsPage />} />
            <Route path="/research" element={<ResearchPage />} />
            <Route path="/risk" element={<RiskPage />} />
            <Route path="/portfolio" element={<Navigate to="/risk" replace />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/settings" element={<SettingsPage />} />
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
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <StoreProvider>
      <BrowserRouter>
        <Layout />
      </BrowserRouter>
    </StoreProvider>
  </React.StrictMode>,
);
