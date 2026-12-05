"""Data source adapters.

Status (see DEVELOPMENT_LOG.md):
- csv_files   : IMPLEMENTED + TESTED on the user's real Yahoo daily files.
- dukascopy   : IMPLEMENTED; decoder TESTED offline; network download NOT testable from the
                build sandbox (outbound blocked) - run on your machine.
- oanda       : IMPLEMENTED against v20 docs; REQUIRES QF_OANDA_TOKEN + account id; untested live.
- ibkr        : IMPLEMENTED via ib_async; REQUIRES running TWS/IB Gateway; untested live.
- calendar    : ForexFactory weekly JSON (free, unofficial) + manual CSV; parser tested offline.
"""
