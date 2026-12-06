# Terminal multi-actifs — version 3 (décembre 2026)

URL publique : https://ai-forex-algorithmic-trading.vercel.app

## Architecture
- **Vercel (Hobby)** : interface React + 5 fonctions (`/api/data`, `/api/chart`, `/api/news`, `/api/calendar`, `/api/health`). Aucune tâche permanente.
- **Worker GitHub Actions `market-scan`** (gratuit, dépôt public) : toutes les heures en semaine, une fois par jour le week-end.
  1. archive actualités + calendrier (`scripts/archive_news.ts`) ;
  2. scan des 107 instruments (`qmulti scan`) avec risque d'événement macro ;
  3. suivi théorique des fiches, risque du portefeuille hypothétique, alertes + Telegram (`qmulti post`) ;
  4. commit dans `data/market` (jamais d'écrasement des jours passés ; chaque scan est journalisé dans `scans/AAAA-MM-JJ.json`).
- **Persistance** : historique versionné dans Git (snapshots, scans, actualités, calendrier, alertes, suivi) ; paramètres utilisateur dans le navigateur.
- **`live-check`** : workflow manuel qui ouvre l'URL publique dans un vrai navigateur (ordinateur + mobile), teste sélecteurs de dates, unités de temps et API.

## Sources connectées
| Domaine | Source | Nature | Limites |
|---|---|---|---|
| Prix (toutes classes) | Yahoo Finance chart v8 (non officiel) | différé | usage personnel, peut changer sans préavis ; 1 min = 7 derniers jours, 5–30 min = 60 jours, 1 h/4 h = 730 jours |
| USD/CNH | Yahoo horaire agrégé en jours UTC | différé | 730 derniers jours |
| Secours | Stooq, Binance (crypto), BCE/Frankfurter (clôture seule), copie stockée (~3 ans) | fin de journée | — |
| Actualités | Fed, BCE, Banque d'Angleterre, Banque du Canada, BLS, SEC, EIA, CNBC, MarketWatch, Financial Times, Yahoo Finance, Investing.com, CoinDesk (RSS publics) | titres + extraits éditeurs | Banque du Canada et BLS refusent les IP Vercel (403) mais passent depuis le worker ; CoinDesk limite le débit (429) |
| Calendrier | Forex Factory hebdomadaire (faireconomy) | prévision + précédent | pas de valeur publiée ; semaine en cours uniquement ; historique = archive du worker |
| Non connectés | Reuters, Bloomberg, Trading Economics | — | licences payantes |

## Coûts d'API (si un jour souhaité — rien n'est souscrit)
- Twelve Data : plan gratuit 8 crédits/min (800/jour) ; payants à partir d'environ 29 $/mois.
- Alpha Vantage : gratuit 25 requêtes/jour ; payant à partir de 49,99 $/mois.
- Reuters/LSEG, Bloomberg : sur devis (licences institutionnelles).

## Notifications Telegram
Secrets GitHub `QF_TELEGRAM_BOT_TOKEN` et `QF_TELEGRAM_CHAT_ID` (variable facultative `QF_TELEGRAM_MIN_SEVERITY`). Sans eux, les alertes restent dans l'application.

## Limites connues
- Aucune donnée temps réel ; aucune valeur publiée dans le calendrier gratuit.
- Classement, sentiment et importance des actualités : règles transparentes par mots-clés, pas d'IA générative ; le ton n'est jamais une prévision.
- Jours fériés des bourses non modélisés dans l'état des marchés.
- Le suivi des fiches est théorique (entrée à la clôture de détection, barres journalières) ; aucune performance réelle (trading réel désactivé).
