// Financial news & market intelligence engine.
// Sources: public RSS/Atom feeds that publishers make available for syndication (headline, link,
// publisher's own short description). Paywalled/licensed wires (Reuters, Bloomberg terminal feeds,
// Trading Economics API) are NOT scraped. Every item keeps its original link, source and timestamp.
// Classification, instrument mapping, importance and tone are rule-based and fully explainable;
// tone describes the headline wording, never a forecast of market direction.
import { UNIVERSE } from "./universe.generated.js";

export type Tier = "official" | "major" | "specialist" | "aggregator";
export interface Feed { id: string; name: string; url: string; tier: Tier; lang?: string; topics?: string[] }

export const FEEDS: Feed[] = [
  { id: "fed", name: "Federal Reserve (press releases)", url: "https://www.federalreserve.gov/feeds/press_all.xml", tier: "official" },
  { id: "ecb", name: "European Central Bank (press)", url: "https://www.ecb.europa.eu/rss/press.html", tier: "official" },
  { id: "boe", name: "Bank of England (news)", url: "https://www.bankofengland.co.uk/rss/news", tier: "official" },
  { id: "boc", name: "Bank of Canada (press releases)", url: "https://www.bankofcanada.ca/content_type/press-releases/feed/", tier: "official" },
  { id: "bls", name: "US Bureau of Labor Statistics", url: "https://www.bls.gov/feed/bls_latest.rss", tier: "official" },
  { id: "sec", name: "US SEC (press releases)", url: "https://www.sec.gov/news/pressreleases.rss", tier: "official" },
  { id: "eia", name: "US EIA (Today in Energy)", url: "https://www.eia.gov/rss/todayinenergy.xml", tier: "official" },
  { id: "cnbc_top", name: "CNBC (top news)", url: "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114", tier: "major" },
  { id: "cnbc_mkts", name: "CNBC (markets)", url: "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258", tier: "major" },
  { id: "mw_top", name: "MarketWatch (top stories)", url: "https://feeds.content.dowjones.io/public/rss/mw_topstories", tier: "major" },
  { id: "mw_pulse", name: "MarketWatch (market pulse)", url: "https://feeds.content.dowjones.io/public/rss/mw_marketpulse", tier: "major" },
  { id: "ft", name: "Financial Times (markets headlines)", url: "https://www.ft.com/markets?format=rss", tier: "major" },
  { id: "yahoo", name: "Yahoo Finance (headlines)", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC,EURUSD%3DX,GC%3DF,CL%3DF,BTC-USD&region=US&lang=en-US", tier: "aggregator" },
  { id: "investing", name: "Investing.com (news)", url: "https://www.investing.com/rss/news.rss", tier: "aggregator" },
  { id: "coindesk", name: "CoinDesk", url: "https://www.coindesk.com/arc/outboundfeeds/rss/", tier: "specialist" },
];

// Sources requested but not connected, with the reason (shown in the UI, never faked).
export const UNAVAILABLE_SOURCES = [
  { name: "Reuters", reason: "plus de flux RSS public depuis 2020 ; l'API d'actualités Reuters/LSEG est une licence payante" },
  { name: "Bloomberg", reason: "actualités uniquement via le Bloomberg Terminal / licence de données payante" },
  { name: "Trading Economics", reason: "l'API exige une clé payante (l'accès invité gratuit est trop limité)" },
  { name: "Company investor-relations sites", reason: "pas de flux commun ; les dates de résultats apparaissent via les titres et le calendrier" },
];

export interface RawItem { title: string; link: string; published: string | null; description: string; source: string; sourceId: string; tier: Tier }

const decode = (s: string) =>
  s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/<[^>]+>/g, " ")
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;|&apos;|&#8217;|&rsquo;/g, "'")
    .replace(/&#8216;|&lsquo;/g, "'").replace(/&#822[01];|&[lr]dquo;/g, '"').replace(/&#8211;|&ndash;/g, "–").replace(/&#8212;|&mdash;/g, "—")
    .replace(/&nbsp;|&#160;/g, " ").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/\s+/g, " ").trim();

const tag = (block: string, name: string) => {
  const m = block.match(new RegExp(`<${name}(?:\\s[^>]*)?>([\\s\\S]*?)</${name}>`, "i"));
  return m ? decode(m[1]) : "";
};

/** RSS 2.0 / RDF / Atom -> items. Unknown or malformed blocks are skipped, never invented. */
export function parseFeed(xml: string, feed: Feed): RawItem[] {
  const out: RawItem[] = [];
  const blocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) ?? xml.match(/<entry[\s>][\s\S]*?<\/entry>/gi) ?? [];
  for (const b of blocks) {
    const title = tag(b, "title");
    let link = tag(b, "link");
    if (!link) {
      const m = b.match(/<link[^>]*href="([^"]+)"/i);
      link = m ? m[1] : "";
    }
    if (!link) link = tag(b, "guid");
    const date = tag(b, "pubDate") || tag(b, "dc:date") || tag(b, "updated") || tag(b, "published");
    const t = date ? Date.parse(date) : NaN;
    if (!title || !/^https?:\/\//.test(link)) continue;
    const desc = tag(b, "description") || tag(b, "summary") || tag(b, "content");
    out.push({ title, link, published: Number.isFinite(t) ? new Date(t).toISOString() : null, description: desc.slice(0, 600), source: feed.name, sourceId: feed.id, tier: feed.tier });
  }
  return out;
}

/* ------------------------------------------------------------------ classification */
export const CATEGORIES = ["Breaking News", "Central Banks", "Inflation", "Interest Rates", "Employment", "Geopolitics", "Corporate Earnings",
  "Mergers & Acquisitions", "Commodities", "Energy", "Futures", "Forex", "Crypto", "Regulatory News"] as const;

const RULES: [typeof CATEGORIES[number], RegExp][] = [
  ["Breaking News", /\b(breaking|just in|urgent|flash)\b/i],
  ["Central Banks", /\b(fed|fomc|federal reserve|powell|ecb|lagarde|bank of england|boe|bailey|bank of canada|boc|macklem|bank of japan|boj|ueda|snb|rba|rbnz|central bank|monetary policy|rate decision|minutes)\b/i],
  ["Inflation", /\b(inflation|cpi|pce|ppi|consumer prices|price index|disinflation|deflation|hicp)\b/i],
  ["Interest Rates", /\b(interest rate|rate cut|rate hike|rates?\b.*\b(hold|unchanged|raise|lower)|basis points|bps|yield|treasur(y|ies)|bond)\b/i],
  ["Employment", /\b(jobs|payrolls|nonfarm|unemployment|jobless|employment|labor market|labour market|wages|jolts)\b/i],
  ["Geopolitics", /\b(war|sanction|tariff|election|invasion|missile|conflict|ceasefire|geopolitic|nato|trade war|embargo|coup|strike on)\b/i],
  ["Corporate Earnings", /\b(earnings|quarterly results|revenue|profit|eps|guidance|beats|misses|outlook|q[1-4] results)\b/i],
  ["Mergers & Acquisitions", /\b(merger|acquisition|acquire[sd]?|takeover|buyout|deal to buy|to buy .* for \$|ipo|spin-?off)\b/i],
  ["Commodities", /\b(gold|silver|copper|platinum|palladium|wheat|corn|soybean|coffee|cocoa|sugar|cotton|commodit)/i],
  ["Energy", /\b(oil|crude|brent|wti|opec|natural gas|lng|gasoline|refiner|energy)\b/i],
  ["Futures", /\b(futures|contract expir|rollover|cme|open interest)\b/i],
  ["Forex", /\b(dollar|euro|yen|sterling|pound|loonie|franc|currenc|forex|fx\b|usd|eur\/|gbp|jpy|cad|aud|nzd|chf|yuan)\b/i],
  ["Crypto", /\b(bitcoin|ethereum|crypto|btc|eth\b|stablecoin|solana|xrp|binance|blockchain|etf flows)\b/i],
  ["Regulatory News", /\b(sec\b|regulator|regulation|lawsuit|fine[ds]?\b|antitrust|probe|investigation|cftc|finra|compliance|ban\b)\b/i],
];

// relation map: what an event usually transmits to, with the reason (explains WHY an item is linked)
const LINKS: { re: RegExp; ids: string[]; why: string }[] = [
  { re: /\b(fed|fomc|federal reserve|powell)\b/i, ids: ["EURUSD", "USDJPY", "GBPUSD", "USDCAD", "GC", "IDX_GSPC", "IDX_NDX", "ZN", "ES"], why: "la Fed fixe les taux américains : paires USD, or (taux réels et dollar), indices actions US et futures sur Treasuries réagissent" },
  { re: /\b(ecb|lagarde|euro ?zone|eurozone)\b/i, ids: ["EURUSD", "EURGBP", "EURJPY", "EURCHF", "IDX_GDAXI", "IDX_STOXX50E", "IDX_FCHI", "6E"], why: "les décisions de la BCE modifient les taux en euro : croisements EUR et indices de la zone euro" },
  { re: /\b(bank of england|boe|bailey|\buk inflation|britain|british)\b/i, ids: ["GBPUSD", "EURGBP", "GBPJPY", "IDX_FTSE"], why: "Banque d'Angleterre / données britanniques : livre sterling et actions britanniques" },
  { re: /\b(bank of canada|boc|macklem|canada|canadian)\b/i, ids: ["USDCAD", "IDX_GSPTSE", "6C"], why: "taux et données canadiens : dollar canadien et TSX" },
  { re: /\b(bank of japan|boj|ueda|japan|japanese|yen)\b/i, ids: ["USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "IDX_N225", "6J"], why: "politique de la BoJ et yen : paires JPY et Nikkei" },
  { re: /\b(china|chinese|yuan|pboc)\b/i, ids: ["USDCNH", "AUDUSD", "HG", "IDX_HSI"], why: "actualité chinoise : yuan, dollar australien (exportations), demande de cuivre et actions de Hong Kong" },
  { re: /\b(opec|crude|oil|brent|wti)\b/i, ids: ["CL", "BZ", "RB", "USDCAD", "XOM", "CVX", "COP"], why: "offre/demande de pétrole : futures sur brut, valeurs énergétiques et dollar canadien (lié au pétrole)" },
  { re: /\bnatural gas|lng\b/i, ids: ["NG"], why: "offre, météo et stocks de gaz : futures sur gaz naturel" },
  { re: /\bgold\b/i, ids: ["GC"], why: "actualité directe sur l'or" },
  { re: /\bsilver\b/i, ids: ["SI"], why: "actualité directe sur l'argent" },
  { re: /\bcopper\b/i, ids: ["HG"], why: "actualité directe sur le cuivre" },
  { re: /\b(wheat|corn|soy(bean)?s?|grain|usda)\b/i, ids: ["ZW", "ZC", "ZS"], why: "récoltes et rapports USDA : futures sur céréales" },
  { re: /\b(coffee|cocoa|sugar|cotton)\b/i, ids: ["KC", "CC", "SB", "CT"], why: "offre de matières premières agricoles (softs)" },
  { re: /\b(cpi|inflation|pce|payrolls|nonfarm|jobs report|unemployment rate|gdp)\b/i, ids: ["EURUSD", "USDJPY", "GC", "IDX_GSPC", "ZN"], why: "les statistiques macro US modifient les anticipations sur la Fed : dollar, or, actions, Treasuries" },
  { re: /\b(tariff|trade war|sanction)\b/i, ids: ["USDCNH", "USDCAD", "USDMXN", "IDX_GSPC", "HG", "ZS"], why: "mesures commerciales : devises, actions et matières premières exposées" },
  { re: /\b(war|missile|invasion|conflict|middle east|ukraine|russia|iran|israel)\b/i, ids: ["CL", "BZ", "GC", "USDCHF", "USDJPY"], why: "risque géopolitique : prime sur l'offre de pétrole et valeurs refuges (or, CHF, JPY)" },
  { re: /\b(bitcoin|btc)\b/i, ids: ["BTC"], why: "actualité directe sur le Bitcoin" },
  { re: /\b(ethereum|ether\b|eth\b)/i, ids: ["ETH"], why: "actualité directe sur Ethereum" },
  { re: /\b(crypto|stablecoin|digital asset)/i, ids: ["BTC", "ETH", "SOL"], why: "actualité de l'ensemble des cryptos" },
  { re: /\b(s&p 500|wall street|stocks|equities|dow|nasdaq)\b/i, ids: ["IDX_GSPC", "IDX_NDX", "IDX_DJI", "ES", "NQ"], why: "actualité du marché actions américain" },
  { re: /\b(semiconductor|chipmaker|chips?\b|ai chips?)/i, ids: ["NVDA", "AMD", "AVGO", "TSM", "ASML", "QCOM", "MU", "INTC"], why: "actualité du secteur des semi-conducteurs" },
];

// company names from the universe (e.g. "Nvidia" -> NVDA), word-boundary matched
const NAME_STOP = new Set(["visa", "target", "meta", "general"]);
const COMPANY: { re: RegExp; id: string }[] = UNIVERSE.filter((u) => u.asset_class === "stock").flatMap((u) => {
  const base = u.name.replace(/\b(inc|corp|corporation|co|ltd|plc|group|holdings|the|& co)\b\.?/gi, "").replace(/[^\w &.-]/g, "").trim();
  const words = [base, u.id.replace(/_TO$/, "")].filter((w) => w.length >= 3 && !NAME_STOP.has(w.toLowerCase()));
  if (!words.length) return []; // e.g. Visa ("visa" is a common word, "V" too short): never match everything
  return [{ re: new RegExp(`\\b(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})\\b`, u.id.length <= 3 ? "" : "i"), id: u.id }];
});

const POS = /\b(beat|beats|surge[sd]?|soar(s|ed)?|jump(s|ed)?|rall(y|ies|ied)|gain(s|ed)?|record high|upgrade[sd]?|strong(er)?|rebound(s|ed)?|boost(s|ed)?|cool(s|ed|ing) inflation|eases?|optimis)/gi;
const NEG = /\b(miss(es|ed)?|plunge[sd]?|slump(s|ed)?|tumble[sd]?|fall(s|en)?|fell|drop(s|ped)?|sink(s)?|sank|downgrade[sd]?|weak(er|ness)?|crash(es|ed)?|recession|fears?|warn(s|ing)?|sell-?off|loss(es)?|default|cut(s)? (jobs|forecast|outlook)|hotter|tariffs?|sanctions?)\b/gi;
const CRITICAL = /\b(rate decision|raises rates|cuts rates|holds rates|emergency|halt(ed)? trading|default(s|ed)?|invasion|declares war|circuit breaker)\b/i;
const HIGH = /\b(fomc|cpi|payrolls|nonfarm|gdp|pce|opec\+? (agrees|cuts|meeting)|earnings|guidance|tariff|sanction|downgrade|bankrupt)/i;

export interface Analysed extends RawItem {
  categories: string[]; instruments: { id: string; why: string }[]; tone: "positive" | "negative" | "neutral"; tone_score: number;
  importance: "low" | "medium" | "high" | "critical"; horizon: string; reliability: "very high" | "high" | "medium"; age_hours: number | null; impact: string;
}

const TIER_REL: Record<Tier, Analysed["reliability"]> = { official: "very high", major: "high", specialist: "medium", aggregator: "medium" };

export function analyse(it: RawItem, now = Date.now()): Analysed {
  const text = `${it.title}. ${it.description}`;
  const cats = RULES.filter(([, re]) => re.test(text)).map(([c]) => c);
  if (it.sourceId === "fed" || it.sourceId === "ecb" || it.sourceId === "boe" || it.sourceId === "boc") cats.includes("Central Banks") || cats.unshift("Central Banks");
  if (it.sourceId === "sec") cats.includes("Regulatory News") || cats.push("Regulatory News");
  if (it.sourceId === "coindesk") cats.includes("Crypto") || cats.push("Crypto");
  const inst = new Map<string, string>();
  for (const l of LINKS) if (l.re.test(text)) for (const id of l.ids) inst.has(id) || inst.set(id, l.why);
  for (const c of COMPANY) if (c.re.test(it.title)) inst.set(c.id, "entreprise citée dans le titre");
  const p = (it.title.match(POS) ?? []).length, n = (it.title.match(NEG) ?? []).length;
  const tone_score = p + n ? (p - n) / (p + n) : 0;
  const tone = tone_score > 0.2 ? "positive" : tone_score < -0.2 ? "negative" : "neutral";
  let importance: Analysed["importance"] = "low";
  if (cats.length || inst.size) importance = "medium";
  if (HIGH.test(text) || (it.tier === "official" && cats.includes("Central Banks"))) importance = "high";
  if (CRITICAL.test(it.title) || cats.includes("Breaking News")) importance = "critical";
  const horizon = cats.includes("Central Banks") || cats.includes("Interest Rates") ? "jours à semaines (anticipations de taux)"
    : cats.includes("Inflation") || cats.includes("Employment") ? "minutes à jours (réévaluation après publication)"
    : cats.includes("Corporate Earnings") ? "1 à 3 séances (dérive post-résultats)"
    : cats.includes("Geopolitics") ? "heures à semaines (selon l'événement)"
    : cats.includes("Mergers & Acquisitions") ? "réévaluation immédiate de la cible, puis plusieurs jours"
    : "heures à jours";
  const age = it.published ? (now - Date.parse(it.published)) / 3_600_000 : null;
  const ids = [...inst.keys()];
  const impact = ids.length
    ? `Impact potentiel sur ${ids.slice(0, 6).join(", ")}${ids.length > 6 ? "…" : ""} : ${[...new Set(inst.values())].slice(0, 2).join(" ; ")}. Ton du titre : ${({ positive: "positif", negative: "négatif", neutral: "neutre" })[tone]} — le ton n'est pas une prévision de direction des prix.`
    : "Aucun lien direct avec les instruments suivis trouvé par les règles.";
  return { ...it, categories: cats.length ? cats : ["General"], instruments: ids.map((id) => ({ id, why: inst.get(id)! })), tone, tone_score: Math.round(tone_score * 100) / 100,
           importance, horizon, reliability: TIER_REL[it.tier], age_hours: age == null ? null : Math.round(age * 10) / 10, impact };
}

/* ------------------------------------------------------------------ de-duplication */
const STOP = new Set("a an the of to in on for and or as at by with from is are be its it this that after over amid says said will may new up down vs us u.s. than into more less how why what who".split(" "));
export const tokens = (s: string) => new Set(s.toLowerCase().replace(/[^a-z0-9$%. ]+/g, " ").split(/\s+/).map((w) => w.replace(/\.$/, "")).filter((w) => w.length > 2 && !STOP.has(w)));

export function similarity(a: Set<string>, b: Set<string>): number {
  let inter = 0;
  for (const x of a) if (b.has(x)) inter++;
  const uni = a.size + b.size - inter;
  return uni ? inter / uni : 0;
}

export interface Cluster {
  key: string; lead: Analysed; sources: { source: string; title: string; link: string; published: string | null; tone: string }[];
  first_seen: string | null; last_seen: string | null; confirmations: number; divergence: string | null;
  categories: string[]; instruments: { id: string; why: string }[]; importance: Analysed["importance"];
}

const RANK = { official: 0, major: 1, specialist: 2, aggregator: 3 } as const;
const IMP = ["low", "medium", "high", "critical"] as const;

/** Groups items about the same event (title-token Jaccard >= threshold within 36 h). */
export function cluster(items: Analysed[], threshold = 0.4): Cluster[] {
  const sorted = [...items].sort((a, b) => (Date.parse(a.published ?? "") || 0) - (Date.parse(b.published ?? "") || 0));
  const groups: { toks: Set<string>; items: Analysed[] }[] = [];
  const seen = new Set<string>();
  for (const it of sorted) {
    if (seen.has(it.link)) continue;
    seen.add(it.link);
    const tk = tokens(it.title);
    const t = Date.parse(it.published ?? "") || 0;
    let g = groups.find((g) => {
      const t0 = Date.parse(g.items[g.items.length - 1].published ?? "") || 0;
      return Math.abs(t - t0) < 36 * 3600_000 && similarity(g.toks, tk) >= threshold;
    });
    if (!g) groups.push((g = { toks: tk, items: [] }));
    else for (const x of tk) g.toks.add(x);
    g.items.push(it);
  }
  return groups.map((g) => {
    const lead = [...g.items].sort((a, b) => RANK[a.tier] - RANK[b.tier] || (Date.parse(a.published ?? "") || 0) - (Date.parse(b.published ?? "") || 0))[0];
    const tones = new Set(g.items.map((x) => x.tone).filter((x) => x !== "neutral"));
    const srcs = new Set(g.items.map((x) => x.sourceId));
    const inst = new Map<string, string>();
    for (const x of g.items) for (const i of x.instruments) inst.has(i.id) || inst.set(i.id, i.why);
    let imp = Math.max(...g.items.map((x) => IMP.indexOf(x.importance)));
    if (srcs.size >= 3 && imp < 3) imp += 1; // widely confirmed events matter more
    const times = g.items.map((x) => x.published).filter(Boolean).sort() as string[];
    return {
      key: lead.link, lead,
      sources: g.items.map((x) => ({ source: x.source, title: x.title, link: x.link, published: x.published, tone: x.tone })),
      first_seen: times[0] ?? null, last_seen: times[times.length - 1] ?? null, confirmations: srcs.size,
      divergence: tones.size > 1 ? "sources differ in tone (some positive, some negative wording)" : null,
      categories: [...new Set(g.items.flatMap((x) => x.categories))], instruments: [...inst].map(([id, why]) => ({ id, why })), importance: IMP[imp],
    };
  }).sort((a, b) => (Date.parse(b.last_seen ?? "") || 0) - (Date.parse(a.last_seen ?? "") || 0));
}

/* ------------------------------------------------------------------ economic calendar */
export interface CalEvent { date: string; country: string; currency: string; title: string; impact: string; forecast: string | null; previous: string | null; actual: string | null; source: string }
const CCY_COUNTRY: Record<string, string> = { USD: "United States", EUR: "Euro area", GBP: "United Kingdom", JPY: "Japan", CAD: "Canada", AUD: "Australia", NZD: "New Zealand", CHF: "Switzerland", CNY: "China", ALL: "Global" };

/** Forex Factory weekly JSON (faireconomy mirror). It has forecast & previous but NO actual values. */
export function parseFFCalendar(rows: any[]): CalEvent[] {
  return (Array.isArray(rows) ? rows : []).filter((r) => r && r.title && r.date).map((r) => ({
    date: new Date(r.date).toISOString(), currency: String(r.country ?? "").toUpperCase(), country: CCY_COUNTRY[String(r.country ?? "").toUpperCase()] ?? String(r.country ?? ""),
    title: String(r.title), impact: String(r.impact ?? "").toLowerCase() || "unknown",
    forecast: r.forecast ? String(r.forecast) : null, previous: r.previous ? String(r.previous) : null, actual: r.actual ? String(r.actual) : null,
    source: "Forex Factory weekly calendar (faireconomy.media)",
  }));
}

export const CCY_INSTRUMENTS: Record<string, string[]> = {
  USD: ["EURUSD", "GBPUSD", "USDJPY", "USDCAD", "AUDUSD", "USDCHF", "GC", "IDX_GSPC", "IDX_NDX", "ES", "NQ", "ZN"],
  EUR: ["EURUSD", "EURGBP", "EURJPY", "EURCHF", "IDX_GDAXI", "IDX_STOXX50E", "IDX_FCHI", "6E"],
  GBP: ["GBPUSD", "EURGBP", "GBPJPY", "IDX_FTSE"], JPY: ["USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "IDX_N225", "6J"],
  CAD: ["USDCAD", "IDX_GSPTSE", "6C", "CL"], AUD: ["AUDUSD", "AUDJPY", "IDX_AXJO"], NZD: ["NZDUSD"], CHF: ["USDCHF", "EURCHF"], CNY: ["USDCNH", "AUDUSD", "HG", "IDX_HSI"],
};

/** Instruments exposed to high-impact events / critical news in the next `hours` - volatility watch. */
export function volatilityWatch(events: CalEvent[], clusters: Cluster[], now = Date.now(), hours = 48) {
  const out = new Map<string, { id: string; reasons: string[]; risks: Set<string> }>();
  const add = (id: string, reason: string, risks: string[]) => {
    const e = out.get(id) ?? { id, reasons: [], risks: new Set<string>() };
    if (e.reasons.length < 4 && !e.reasons.includes(reason)) e.reasons.push(reason);
    risks.forEach((r) => e.risks.add(r));
    out.set(id, e);
  };
  for (const ev of events) {
    const t = Date.parse(ev.date);
    if (ev.impact !== "high" || t < now - 3600_000 || t > now + hours * 3600_000) continue;
    for (const id of CCY_INSTRUMENTS[ev.currency] ?? [])
      add(id, `${ev.currency} ${ev.title} (${new Date(t).toISOString().slice(0, 16).replace("T", " ")} UTC)`, ["volatility spike", "sudden moves", "wider spreads / thinner liquidity", "slippage on stops"]);
  }
  for (const c of clusters) {
    if (c.importance !== "critical" && !(c.importance === "high" && c.confirmations >= 2)) continue;
    if ((Date.parse(c.last_seen ?? "") || 0) < now - 24 * 3600_000) continue;
    for (const i of c.instruments.slice(0, 8)) add(i.id, `actualité : ${c.lead.title.slice(0, 90)}`, ["trend change risk", "gap risk at the next open", "execution risk"]);
  }
  return [...out.values()].map((x) => ({ id: x.id, reasons: x.reasons, risks: [...x.risks] })).sort((a, b) => b.reasons.length - a.reasons.length);
}
