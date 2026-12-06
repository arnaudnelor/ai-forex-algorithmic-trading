// French rendering of the engine's explanation strings (the engine and its archived snapshots
// keep stable English keys; the interface translates them). Unknown text is shown unchanged.
const RULES: [RegExp, string][] = [
  [/historical rule performance/g, "performance historique des règles"], [/trend strength/g, "force de tendance"], [/relative strength/g, "force relative"],
  [/volatility conditions/g, "conditions de volatilité"], [/cost efficiency/g, "efficacité des coûts"], [/risk\/reward/g, "risque/rendement"],
  [/market regime/g, "régime de marché"], [/\bliquidity\b/g, "liquidité"],
  [/overextended: RSI (\d+) - do not chase/g, "sur-extension : RSI $1 — ne pas courir après le prix"],
  [/price ([\d.]+) ATR from EMA20 - stretched/g, "prix à $1 ATR de l'EMA20 — tendu"],
  [/abnormal 1-day move \(([^)]+) sigma\) - wait for confirmation/g, "mouvement anormal sur 1 jour ($1 σ) — attendre une confirmation"],
  [/stale data \(last bar ([^)]+)\)/g, "données périmées (dernière barre $1)"], [/stale data/g, "données périmées"],
  [/no directional agreement \(([^)]*)\)/g, "pas d'accord directionnel ($1)"],
  [/short history \((\d+) bars\)/g, "historique court ($1 barres)"], [/fallback source (\S+)/g, "source de secours $1"],
  [/close-only data \(no intraday range\)/g, "données de clôture seule (pas d'amplitude intrajournalière)"],
  [/high-impact event in ([\d.]+)h: /g, "événement à fort impact dans $1 h : "], [/macro event risk x([\d.]+)/g, "risque d'événement macro ×$1"],
  [/macro event: /g, "événement macro : "], [/ in ([\d.]+)h\b/g, " dans $1 h"],
  [/volatility in the top 15% of its 2-year range/g, "volatilité dans les 15 % les plus élevés de sa plage sur 2 ans"],
  [/cash index - requires a futures\/CFD\/ETF proxy; basis and hours differ/g, "indice au comptant — nécessite un future, un CFD ou un ETF ; base et horaires différents"],
  [/futures roll and contract expiry \(see Futures terminal\)/g, "roll et échéance des contrats (voir Futures)"],
  [/single-stock event risk \(earnings, guidance\) - not modelled/g, "risque d'événement propre à l'action (résultats, prévisions) — non modélisé"],
  [/24\/7 trading, weekend gaps and exchange-specific prices/g, "cotation 24 h/24, écarts de week-end et prix propres à chaque plateforme"],
  [/in a (\d+)% drawdown from its 52-week high/g, "en baisse de $1 % depuis son plus haut sur 52 semaines"],
  [/central-bank \/ macro event risk; check the economic calendar/g, "risque banques centrales / macro : consulter le calendrier économique"],
  [/low reliability: /g, "fiabilité faible : "], [/volatility at an extreme of its 2-year range/g, "volatilité à un extrême de sa plage sur 2 ans"],
  [/weak score \((\d+)\): /g, "score faible ($1) : "],
  [/price reaches the stop \(([^)]+)\); loss = 1R plus costs; slippage beyond the stop not included/g, "le prix atteint le stop ($1) ; perte = 1 R plus coûts ; glissement au-delà du stop non inclus"],
  [/partial follow-through: exit at \+1R \(or at the target if closer\)/g, "suivi partiel : sortie à +1 R (ou à l'objectif s'il est plus proche)"],
  [/target reached \(([^)]+)\)/g, "objectif atteint ($1)"],
  [/daily close below (\S+) \(stop level\)/g, "clôture journalière sous $1 (niveau du stop)"], [/daily close above (\S+) \(stop level\)/g, "clôture journalière au-dessus de $1 (niveau du stop)"],
  [/EMA20 crosses below EMA50 \(trend failure\)/g, "l'EMA20 passe sous l'EMA50 (échec de tendance)"], [/EMA20 crosses above EMA50 \(trend failure\)/g, "l'EMA20 passe au-dessus de l'EMA50 (échec de tendance)"],
  [/volatility regime turns VOLATILE \(risk of gap through stop\)/g, "le régime de volatilité devient VOLATIL (risque de gap au-delà du stop)"],
  [/holding period exceeded \(([^)]+)\) without progress/g, "durée de détention dépassée ($1) sans progrès"],
  [/capital ([\d,]+), risk ([\d.]+)% per trade, round-trip cost ([\d.]+) bps \(estimate\), entry at the last close; scenarios are illustrative outcomes, not probabilities/g,
    "capital $1, risque $2 % par trade, coût aller-retour $3 pb (estimation), entrée à la dernière clôture ; scénarios illustratifs, pas des probabilités"],
  [/minutes to hours/g, "minutes à heures"], [/intraday \(< 1 day\)/g, "intrajournalier (< 1 jour)"], [/(\d+) to (\d+) trading days/g, "$1 à $2 séances"], [/1 to 3 months/g, "1 à 3 mois"],
  [/beyond the 20-day swing low/g, "sous le plus bas de swing 20 j"], [/beyond the 20-day swing high/g, "au-dessus du plus haut de swing 20 j"], [/ x ATR/g, " × ATR"],
  [/52-week extreme/g, "extrême 52 semaines"],
  [/\b(momentum|trend|rsi|macd|ema|weekly) up\b/g, "$1 ↑"], [/\b(momentum|trend|rsi|macd|ema|weekly) down\b/g, "$1 ↓"], [/\b(momentum|trend|rsi|macd|ema|weekly) flat\b/g, "$1 →"],
  [/score >= 60, reliability Medium\/High, clear direction, risk\/reward >= 1\.5/g, "score ≥ 60, fiabilité moyenne/élevée, direction claire, risque/rendement ≥ 1,5"],
  // trading hours (config)
  [/Sun 17:00 - Fri 17:00 New York \(24h\)/g, "dim. 17:00 → ven. 17:00 New York (24 h)"], [/CME Globex ~23h Sun-Fri/g, "CME Globex ~23 h/24, dim.–ven."],
  [/ICE \(session varies\)/g, "ICE (séance variable)"], [/US 09:30-16:00 NY/g, "États-Unis 09:30-16:00 New York"],
];
const REGIME: Record<string, string> = { TRENDING_UP: "tendance haussière", TRENDING_DOWN: "tendance baissière", RANGING: "range", VOLATILE: "volatil", QUIET: "calme" };

export function fr(s: unknown): string {
  if (typeof s !== "string") return s == null ? "" : String(s);
  let x = s;
  for (const [re, to] of RULES) x = x.replace(re, to);
  return x;
}
export const frList = (a: unknown) => (Array.isArray(a) ? a.map(fr) : []);
export const regimeFr = (r: unknown) => REGIME[String(r)] ?? fr(r);
