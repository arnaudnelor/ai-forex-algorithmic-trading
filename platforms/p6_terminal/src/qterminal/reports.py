"""Performance reporting engine (module E): daily trading, daily risk, weekly strategy,
monthly performance and strategy validation reports. Export: JSON, Markdown, Excel, PDF.
All figures come from the database (trades, fills, equity snapshots, risk incidents,
backtest runs) - templates never contain hand-written numbers."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pandas as pd

from qcore.db import Repository
from qcore.jsonutil import jsonable
from qcore.metrics import performance_report, trade_stats


def _day_bounds(d: date) -> tuple[datetime, datetime]:
    s = datetime.combine(d, time.min, tzinfo=timezone.utc)
    return s, s + timedelta(days=1)


def _trades_df(trades) -> pd.DataFrame:
    if not trades:
        return pd.DataFrame(columns=["closed_at", "symbol", "strategy_id", "side", "units", "entry_price", "exit_price", "exit_reason", "net_pnl", "costs", "r_multiple"])
    return pd.DataFrame([{k: getattr(t, k) if k != "side" else t.side.value for k in
                          ("closed_at", "symbol", "strategy_id", "side", "units", "entry_price", "exit_price", "exit_reason", "net_pnl", "costs", "r_multiple")}
                         for t in trades])


class ReportBuilder:
    def __init__(self, repo: Repository, account: str = "paper", out_dir: str | Path = "reports/generated") -> None:
        self.repo, self.account = repo, account
        self.out = Path(out_dir)

    # ------------------------------------------------------------------ builders
    def daily_trading(self, d: date) -> dict:
        s, e = _day_bounds(d)
        trades = self.repo.trades(s, e)
        fills = [f for f in self.repo.recent_fills(10_000) if s <= (f["ts"] if f["ts"].tzinfo else f["ts"].replace(tzinfo=timezone.utc)) < e]
        orders = [o for o in self.repo.recent_orders(10_000) if str(o["created_at"])[:10] == d.isoformat()]
        st = trade_stats(trades)
        by_strat = defaultdict(float)
        for t in trades:
            by_strat[t.strategy_id] += t.net_pnl
        return {"type": "daily_trading", "date": d.isoformat(), "account": self.account, "summary": {
                    "net_pnl": sum(t.net_pnl for t in trades), "trades": st["n_trades"], "win_rate": st["win_rate"], "profit_factor": st["profit_factor"],
                    "orders": len(orders), "fills": len(fills), "commission": sum(f["commission"] for f in fills),
                    "spread_cost": sum(f["spread_cost"] for f in fills),
                    "avg_slippage_pips": (sum(f["slippage_pips"] for f in fills) / len(fills)) if fills else None},
                "pnl_by_strategy": dict(by_strat), "trades": _trades_df(trades).to_dict("records"), "fills": fills}

    def daily_risk(self, d: date, risk_snapshot: dict | None = None) -> dict:
        s, e = _day_bounds(d)
        inc = [i for i in self.repo.incidents(500) if s <= (i["ts"] if i["ts"].tzinfo else i["ts"].replace(tzinfo=timezone.utc)) < e]
        eq = self.repo.equity_curve(self.account)
        day_eq = eq[(eq.index >= s) & (eq.index < e)] if len(eq) else eq
        return {"type": "daily_risk", "date": d.isoformat(), "account": self.account,
                "equity_start": float(day_eq.iloc[0]) if len(day_eq) else None, "equity_end": float(day_eq.iloc[-1]) if len(day_eq) else None,
                "intraday_max_drawdown_pct": float((day_eq / day_eq.cummax() - 1).min() * 100) if len(day_eq) else None,
                "incidents": inc, "risk_snapshot": risk_snapshot or {}}

    def period_performance(self, start: date, end: date, kind: str) -> dict:
        s, e = _day_bounds(start)[0], _day_bounds(end)[1]
        trades = self.repo.trades(s, e)
        eq = self.repo.equity_curve(self.account)
        eq = eq[(eq.index >= s) & (eq.index < e)] if len(eq) else eq
        daily = eq.resample("1D").last().dropna() if len(eq) else eq
        rep = performance_report(daily, 260, trades).to_dict() if len(daily) > 1 else {"note": "insufficient equity history"}
        df = _trades_df(trades)
        strat = {}
        for sid, g in df.groupby("strategy_id") if len(df) else []:
            ts_ = trade_stats([t for t in trades if t.strategy_id == sid])
            strat[sid] = {"net_pnl": float(g["net_pnl"].sum()), **{k: ts_[k] for k in ("n_trades", "win_rate", "profit_factor", "expectancy")}}
        pnl_daily = daily.diff().dropna()
        return {"type": kind, "start": start.isoformat(), "end": end.isoformat(), "account": self.account, "metrics": rep,
                "pnl_daily": {str(k.date()): float(v) for k, v in pnl_daily.items()},
                "pnl_weekly": {str(k.date()): float(v) for k, v in pnl_daily.resample("W-FRI").sum().items()} if len(pnl_daily) else {},
                "pnl_monthly": {str(k.date()): float(v) for k, v in pnl_daily.resample("ME").sum().items()} if len(pnl_daily) else {},
                "by_strategy": strat}

    def weekly_strategy(self, week_end: date) -> dict:
        return self.period_performance(week_end - timedelta(days=6), week_end, "weekly_strategy")

    def monthly_performance(self, year: int, month: int) -> dict:
        start = date(year, month, 1)
        end = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
        return self.period_performance(start, end, "monthly_performance")

    def strategy_validation(self) -> dict:
        runs = self.repo.backtest_runs(500)
        latest = {}
        for r in runs:
            latest.setdefault(r["strategy_id"], r)
        rows = []
        for sid, r in latest.items():
            o = r["out_of_sample"] or {}
            rob = (r["robustness"] or {})
            rows.append({"strategy": sid, "decision": r["decision"], "oos_sharpe": o.get("sharpe"), "oos_return": o.get("total_return"),
                         "oos_max_dd": o.get("max_drawdown"), "oos_trades": o.get("n_trades"),
                         "pbo": (rob.get("overfitting") or {}).get("pbo"), "dsr": (rob.get("overfitting") or {}).get("dsr"),
                         "data_source": r["data_source"], "run_id": r["run_id"], "reasons": r["decision_reasons"]})
        return {"type": "strategy_validation", "generated": datetime.now(timezone.utc).isoformat(), "strategies": rows}

    # ------------------------------------------------------------------ exporters
    def export(self, report: dict, name: str, formats: tuple[str, ...] = ("json", "md", "xlsx", "pdf")) -> dict[str, Path]:
        self.out.mkdir(parents=True, exist_ok=True)
        rep = jsonable(report)
        paths = {}
        if "json" in formats:
            p = self.out / f"{name}.json"
            p.write_text(json.dumps(rep, indent=2))
            paths["json"] = p
        if "md" in formats:
            p = self.out / f"{name}.md"
            p.write_text(to_markdown(rep))
            paths["md"] = p
        if "xlsx" in formats:
            p = self.out / f"{name}.xlsx"
            to_excel(rep, p)
            paths["xlsx"] = p
        if "pdf" in formats:
            p = self.out / f"{name}.pdf"
            to_pdf(rep, p)
            paths["pdf"] = p
        return paths


def _flatten(d: dict, prefix: str = "") -> list[tuple[str, object]]:
    out = []
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and v and not any(isinstance(x, (dict, list)) for x in v.values()):
            out += _flatten(v, key + ".")
        elif not isinstance(v, (list, dict)):
            out.append((key, v))
    return out


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:,.4f}" if abs(v) < 10 else f"{v:,.2f}"
    return "" if v is None else str(v)


def to_markdown(rep: dict) -> str:
    title = rep.get("type", "report").replace("_", " ").title()
    lines = [f"# {title}", "", f"Period: {rep.get('date') or (rep.get('start', '') + ' -> ' + rep.get('end', ''))} - account `{rep.get('account', '')}`", ""]
    scalars = _flatten({k: v for k, v in rep.items() if k not in ("type",)})
    if scalars:
        lines += ["| Field | Value |", "|---|---|"] + [f"| {k} | {_fmt(v)} |" for k, v in scalars]
    for k, v in rep.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            cols = list(v[0].keys())[:10]
            lines += ["", f"## {k.replace('_', ' ').title()}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
            lines += ["| " + " | ".join(_fmt(r.get(c)) for c in cols) + " |" for r in v[:200]]
        elif isinstance(v, dict) and v and any(isinstance(x, dict) for x in v.values()):
            lines += ["", f"## {k.replace('_', ' ').title()}", "", "```json", json.dumps(v, indent=2, default=str)[:6000], "```"]
    if rep.get("type") in ("daily_trading", "weekly_strategy", "monthly_performance"):
        lines += ["", "> Simulation/paper results unless the account says otherwise. Past performance does not predict future results."]
    return "\n".join(lines) + "\n"


def to_excel(rep: dict, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Field", "Value"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
    for k, v in _flatten(rep):
        ws.append([k, v if isinstance(v, (int, float)) or v is None else str(v)])
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 28
    for k, v in rep.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            sh = wb.create_sheet(k[:31])
            cols = list(v[0].keys())
            sh.append(cols)
            for c in sh[1]:
                c.font = Font(bold=True)
            for r in v:
                sh.append([r.get(c) if isinstance(r.get(c), (int, float)) or r.get(c) is None else str(r.get(c)) for c in cols])
        elif isinstance(v, dict) and v and all(isinstance(x, (int, float)) or x is None for x in v.values()) and len(v) > 3:
            sh = wb.create_sheet(k[:31])
            sh.append(["key", "value"])
            for kk, vv in v.items():
                sh.append([kk, vv])
    wb.save(path)


def to_pdf(rep: dict, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(path), pagesize=A4, title=rep.get("type", "report"))
    story = [Paragraph(rep.get("type", "report").replace("_", " ").title(), styles["Title"]),
             Paragraph(f"Period: {rep.get('date') or (str(rep.get('start')) + ' to ' + str(rep.get('end')))} - account {rep.get('account', '')}", styles["Normal"]),
             Spacer(1, 10)]
    rows = [["Field", "Value"]] + [[k, _fmt(v)[:60]] for k, v in _flatten(rep)[:60]]
    t = Table(rows, colWidths=[260, 220])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    story.append(t)
    for k, v in rep.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            cols = list(v[0].keys())[:7]
            story += [Spacer(1, 12), Paragraph(k.replace("_", " ").title(), styles["Heading2"])]
            data = [cols] + [[_fmt(r.get(c))[:18] for c in cols] for r in v[:40]]
            tt = Table(data)
            tt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 6.5),
                                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF5"))]))
            story.append(tt)
    story += [Spacer(1, 14), Paragraph("Generated by QuantForge. Simulation/paper results unless stated. Not investment advice.", styles["Italic"])]
    doc.build(story)
