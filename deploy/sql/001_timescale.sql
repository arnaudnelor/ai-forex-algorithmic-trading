-- Runs once when the TimescaleDB container initialises. Tables themselves are created by
-- qcore.db.init_db(), which also converts bars/ticks/equity_snapshots to hypertables when the
-- extension is available. Compression/retention policies below are applied after init_db by
-- scripts/apply_timescale_policies.sql (optional).
CREATE EXTENSION IF NOT EXISTS timescaledb;
