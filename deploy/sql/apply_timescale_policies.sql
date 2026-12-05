-- Optional, after the first application start (tables exist):
--   psql "$QF_DATABASE_URL" -f deploy/sql/apply_timescale_policies.sql
ALTER TABLE ticks SET (timescaledb.compress, timescaledb.compress_segmentby = 'symbol');
SELECT add_compression_policy('ticks', INTERVAL '7 days', if_not_exists => TRUE);
ALTER TABLE bars SET (timescaledb.compress, timescaledb.compress_segmentby = 'symbol,timeframe');
SELECT add_compression_policy('bars', INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_retention_policy('ticks', INTERVAL '365 days', if_not_exists => TRUE);
