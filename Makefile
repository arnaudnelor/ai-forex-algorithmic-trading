PY ?= python
PIP ?= $(PY) -m pip
PKGS = -e packages/qcore[postgres,redis] -e platforms/p1_market_intel -e platforms/p5_risk -e platforms/p2_research_lab \
       -e platforms/p3_signal_engine -e platforms/p4_execution -e platforms/p6_terminal -e platforms/p7_multiasset

install:            ## install all seven packages (editable) + test deps
	$(PIP) install $(PKGS) -r requirements-dev.txt

test:               ## unit + real-data tests for every platform
	$(PY) -m pytest packages/qcore/tests platforms/*/tests -q

test-integration:   ## PostgreSQL/TimescaleDB + Redis (needs QF_TEST_PG_URL / QF_TEST_REDIS_URL)
	$(PY) -m pytest tests/integration -q

research:           ## full research programme -> reports/research
	$(PY) scripts/run_research.py

e2e:                ## end-to-end acceptance run -> reports/E2E_RESULT.md
	$(PY) scripts/run_e2e.py

frontend:           ## build the React terminal
	cd platforms/p6_terminal/frontend && npm install && npm run build

serve:              ## terminal on http://127.0.0.1:8000 (add ARGS=--replay to run a simulation at start)
	qterminal serve $(ARGS)

scan:               ## multi-asset scan -> data/market (needs internet)
	qmulti scan

web-test:           ## Vercel API + indicator tests (Node)
	npm install && npm test && npm run typecheck

docker-up:
	docker compose -f deploy/docker-compose.yml --env-file .env up -d --build

.PHONY: install test test-integration research e2e frontend serve docker-up
