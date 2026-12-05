# Broker comparison for a Canadian resident (researched December 2026 — verify before opening an account)

Brokers' product terms change. Every claim below links to its source; nothing here was tested with a live
account. **Confirm eligibility, instruments and API terms with the broker for your exact account type.**

| | Interactive Brokers (IBKR Canada) | OANDA (Canada) | FXCM / Forex.com / AvaTrade via Friedberg Direct and others |
|---|---|---|---|
| Regulation | CIRO dealer member (IBKR Canada Inc.) | CIRO (OANDA (Canada) Corporation ULC) | Varies: some operate through CIRO members (e.g. FXCM via Friedberg Direct) |
| FX product | Spot FX on IdealPro (agency, interbank quotes) | FX CFDs (OTC, OANDA is counterparty) | CFDs (OTC) |
| API | TWS API / IB Gateway (`ib_async` Python library), Web API | v20 REST + streaming, free practice environment | FIX / Java / ForexConnect (Friedberg Direct) |
| Paper trading via API | Yes (paper account, TWS port 7497 / Gateway 4002) | Yes (fxTrade Practice: api-fxpractice.oanda.com) | Demo accounts, API availability varies |
| Historical data via API | Yes (pacing limits) | Yes, candles back to 2005 incl. bid/ask | Varies |
| Costs | Explicit commission 0.2 bp (lowest tier) with USD 2 min per order + raw spread | Spread-based (or core pricing + commission depending on account) | Mostly spread-based |
| Size constraints | IdealPro minimum ≈ USD 25,000; smaller orders are odd lots with slightly worse prices | Unit-level sizing (1 unit) | Usually micro lots |
| Canadian API restriction | IBKR Canada blocks API orders for **products traded on Canadian marketplaces**; spot FX on IdealPro is not listed as affected — confirm for your account | Accounts available to anyone with a Canadian bank account | Depends on entity |
| QuantForge adapter | `qexec.brokers.ibkr.IBKRBroker`, `qmarket.adapters.ibkr` (untested live) | `qexec.brokers.oanda.OandaBroker`, `qmarket.adapters.oanda` (untested live) | Not implemented |

### Recommendation for this project
1. **Start paper trading on an OANDA practice account.** It is free, needs no market-data subscription, has a
   REST API matching QuantForge's adapter, fine-grained unit sizing (important for a small account and for
   scalping with 0.25% risk per trade), and bid/ask historical candles for research.
2. **Use IBKR when account size makes IdealPro minimums irrelevant** (orders ≥ ~USD 25k) and you want agency
   execution with explicit commissions. Re-check the Canadian API restriction with IBKR support first.
3. Treat **OANDA practice fills as optimistic** for scalping (practice environments may not reproduce live
   liquidity); measure slippage again in the first live weeks with minimal size.

### Sources
* IBKR – IdealPro venue, commission 0.2–0.1 bp with USD 2 minimum: https://ibkb.interactivebrokers.com/ru/tag/forex?page=3
* IBKR – IdealPro minimum ≈ USD 25,000: https://ibkb.interactivebrokers.com/node/1459 and https://interactivebrokers.ca/en/index.php?f=5479
* IBKR – odd lots re-routed to the small-order venue: https://ibkb.interactivebrokers.com/it/node/1285
* IBKR – Canadian residents restricted from programmatically trading Canadian products: https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products
* ib_async (maintained successor of ib_insync): https://github.com/ib-api-reloaded/ib_async
* OANDA v20 API introduction & practice environment: https://developer.oanda.com/rest-live-v20/introduction/ , https://developer.oanda.com/rest-live-v20/development-guide
* OANDA Canada account eligibility & API licence: https://www.oanda.com/resources/legal/canada , https://legal.oanda.com/ocan/api_license_agreement_ocan/en
* Friedberg Direct API offerings (FIX/Java/ForexConnect): https://www.fxcm.com/ca/help/c/trading/api-trading/
* CIRO regulation context: https://www.dailyforex.com:443/forex-articles/2019/11/forex-regulations-in-canada/126927
