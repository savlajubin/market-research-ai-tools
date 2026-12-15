#!/usr/bin/env python3
"""
Daily brief engine.

Runs every data pull the daily brief needs (in parallel, each one allowed to
fail on its own), computes every number with brief_calcs, and prints one JSON
document. The writing step reads this and does no arithmetic of its own.

Read-only by default. --apply-ibkr lets it correct IBKR drift through
ibkr_flex.py's guarded --apply (never --allow-removals).

Usage:
    python3 scripts/brief_engine.py                 # report only
    python3 scripts/brief_engine.py --apply-ibkr    # also fix IBKR drift
Prints a compact JSON; the full output (per-lot tax scenarios, timings) is
saved to data/cache/brief_engine_latest.json.
"""

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brief_calcs as bc  # noqa: E402
from paths import CACHE_DIR, DATA_DIR, ROOT  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
DECISIONS_FILE = DATA_DIR / "decisions.json"
THESIS_FILE = DATA_DIR / "thesis.json"
OUT_FILE = CACHE_DIR / "brief_engine_latest.json"
DEFAULT_DECISIONS = {"home_currency": "AUD", "de_minimis_pct": 1.0, "mover_pct": 3.0,
                     "de_minimis_mover_pct": 5.0, "betashares_stale_days": 90,
                     "dividend_withholding_pct": {}, "exit_watch": {}}


class Runner:
    """Runs toolkit scripts and records what failed."""

    def __init__(self):
        self.status: Dict[str, Dict] = {}

    def run(self, key: str, args: List[str], timeout: int = 300) -> Optional[Dict]:
        started = time.time()
        try:
            r = subprocess.run([sys.executable, str(SCRIPTS / args[0])] + args[1:], cwd=ROOT,
                               capture_output=True, text=True, timeout=timeout)
            data = json.loads(r.stdout) if r.stdout.strip() else None
            ok = data is not None and not (isinstance(data, dict) and data.get("error"))
            err = None if ok else ((data or {}).get("error") if isinstance(data, dict) else None) or \
                (r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"exit {r.returncode}")
        except subprocess.TimeoutExpired:
            data, ok, err = None, False, f"timed out after {timeout}s"
        except json.JSONDecodeError:
            data, ok, err = None, False, "output was not JSON"
        self.status[key] = {"ok": ok, "seconds": round(time.time() - started, 1), **({"error": err} if err else {})}
        return data

    def many(self, jobs: Dict[str, List[str]], workers: int = 6) -> Dict[str, Optional[Dict]]:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {k: pool.submit(self.run, k, a) for k, a in jobs.items()}
            return {k: f.result() for k, f in futures.items()}


def load_decisions() -> Dict:
    if DECISIONS_FILE.exists():
        return {**DEFAULT_DECISIONS, **json.loads(DECISIONS_FILE.read_text())}
    return DEFAULT_DECISIONS


def held_symbols(state: Dict) -> List[str]:
    return sorted({p["symbol"] for a in state.get("accounts", {}).values()
                   for p in a.get("positions", []) if (p.get("quantity") or 0) > 0})


def news_digest(n: Optional[Dict]) -> Dict:
    if not n:
        return {"coverage": "failed"}
    arts = n.get("articles") or []
    return {"coverage": "none" if not arts else "some", "article_count": len(arts),
            "sources": n.get("data_sources"), "sentiment": (n.get("sentiment") or {}).get("label"),
            "titles": [{"published": (a.get("published") or "")[:10], "source": a.get("source"),
                        "title": a.get("title")} for a in arts[:8]]}


def macro_digest(m: Optional[Dict]) -> Optional[Dict]:
    if not m:
        return None
    env = m.get("macro_environment", {})
    return {"data_quality": m.get("data_quality"), "missing_signals": m.get("missing_signals"),
            "monetary_policy": env.get("monetary_policy"), "inflation": env.get("inflation"),
            "growth": env.get("growth"), "yield_curve": env.get("yield_curve"),
            "volatility": env.get("volatility"), "sectors_1m": {k: v.get("return_1m") for k, v in
                                                               (m.get("sector_performance") or {}).items()}}


def trigger_block(trig_cfg: Optional[Dict], symbol: str, spot: float, shares: float, avg_cost: float,
                  aud_per_usd: float, today: date) -> Optional[Dict]:
    if not trig_cfg or trig_cfg.get("price") is None:
        return None
    price = trig_cfg["price"]
    out = {**trig_cfg, **bc.at_price(price, spot, shares, avg_cost, aud_per_usd)}
    if trig_cfg.get("excludes_lots"):
        try:
            import lots
            mine = [l for l in lots.load_lots()["lots"] if l["symbol"] == symbol]
        except Exception:
            mine = []
        scope = bc.trigger_scope(trig_cfg, mine, shares, today)
        out["scope"] = scope
        cost = scope["in_scope_avg_cost"] or avg_cost
        covered = bc.at_price(price, spot, scope["in_scope_shares"], cost, aud_per_usd)
        out.update({"profit_usd": covered["profit_usd"], "profit_aud": covered["profit_aud"],
                    "profit_basis": f"{scope['in_scope_shares']:g} shares the trigger covers today"})
    return out


def exit_watch(symbol: str, cfg: Dict, quote: Dict, position: Dict, data: Dict, aud_per_usd: float,
               fx_rate: float, prior_state: Optional[Dict], today: date, withholding: float) -> Dict:
    """Everything the brief says about one exit-watch holding."""
    spot = quote["price"]
    shares, avg_cost = position["quantity"], position["avg_cost"]
    daily, weekly, fund = data["tech_daily"] or {}, data["tech_weekly"] or {}, data["fundamental"] or {}
    risk, peers, rec = data["risk"] or {}, data["peers"] or {}, data["recommend"] or {}
    analyst = fund.get("analyst") or {}
    mean, high = analyst.get("price_target_mean"), analyst.get("price_target_high")
    f = fund.get("fundamentals") or {}
    val = bc.valuation_ceiling(spot, f.get("pe_ratio"), f.get("forward_pe"))

    cand = bc.exit_zone_candidate(spot, daily, weekly, mean, high, val)
    zone = bc.apply_hysteresis(cand, spot, prior_state)
    trig = (cfg.get("trigger") or {}).get("price")
    money = lambda p: bc.at_price(p, spot, shares, avg_cost, aud_per_usd)  # noqa: E731

    earnings = bc.earnings_context(fund, spot, trig, zone["low"])
    hold = bc.hold_test(spot, (earnings or {}).get("date_us"), cfg.get("hold_horizon", "9999-12-31"),
                        mean, daily, weekly, rec.get("action"))

    lots_report = None
    try:
        import lots
        prices = sorted({p for p in (spot, trig, zone["low"], zone["high"]) if p})
        lots_report = lots.report(symbol, prices, None, spot={"price": spot, "as_of_date": quote.get("as_of_date")},
                                  fx={"rate": fx_rate, "as_of": None}, held=shares, today=today)
    except Exception as e:
        lots_report = {"error": str(e)}

    rm = risk.get("risk_metrics") or {}
    cmp = (peers.get("comparison") or {})
    fcf, mcap = f.get("free_cash_flow"), f.get("market_cap")
    return {
        "symbol": symbol, "spot": spot, "change_pct": quote.get("change_pct"), "as_of_date": quote.get("as_of_date"),
        "previous_close_date": quote.get("previous_close_date"),
        "shares": shares, "avg_cost": avg_cost, "position_value_usd": bc._r(shares * spot),
        "profit_at_spot": money(spot),
        "zone": {**zone, "position": bc.zone_position(spot, zone["low"], zone["high"]),
                 "at_low": money(zone["low"]) if zone["low"] else None,
                 "at_high": money(zone["high"]) if zone["high"] else None},
        "trigger": trigger_block(cfg.get("trigger"), symbol, spot, shares, avg_cost, aud_per_usd, today),
        "watch": [{**w, **money(w["price"])} for w in cfg.get("watch", [])],
        "stop": cfg.get("stop"),
        "hold_test": hold,
        "earnings": earnings,
        "analyst": {"mean": mean, "high": high, "low": analyst.get("price_target_low"),
                    "num_analysts": analyst.get("num_analysts"), "recommendation": analyst.get("recommendation"),
                    "spot_vs_mean_pct": bc.pct_change(mean, spot) if mean else None,
                    "rating_mix": analyst.get("rating_mix"), "recent_actions": analyst.get("recent_actions")},
        "recommend": {"action": rec.get("action"), "confidence": rec.get("confidence")},
        "valuation": {"forward_pe": f.get("forward_pe"), "trailing_pe": f.get("pe_ratio"),
                      "fcf_yield_pct": bc._r(fcf / mcap * 100) if fcf and mcap else None,
                      "vs_peers": {k: cmp.get(k) for k in ("forward_pe", "fcf_yield_pct", "revenue_growth_pct",
                                                           "change_1y_pct") if cmp.get(k)},
                      "peer_group": peers.get("group"),
                      "peers": [p.get("symbol") for p in peers.get("peers", [])]},
        "risk": {"volatility_annual_pct": bc._r((rm.get("volatility_annual") or 0) * 100),
                 "below_peak_pct": bc._r(abs(rm.get("current_drawdown") or 0) * 100),
                 "peak_close": rm.get("peak_close"), "peak_date": rm.get("peak_date"),
                 "recommended_position_pct": risk.get("recommended_position_pct")},
        "trend": bc.trend_words(spot, daily, weekly),
        "long_term": bc.long_term_view(fund, spot, shares, avg_cost, aud_per_usd),
        "tax": bc.tax_summary(lots_report, trig, spot),
        "tax_detail": lots_report,
        "dividend_soon": bc.dividend_soon(fund, shares, today, withholding),
    }


def build(apply_ibkr: bool = False) -> Dict:
    today = date.today()
    started = time.time()
    decisions = load_decisions()
    run = Runner()

    a = run.many({
        "portfolio": ["portfolio_manager.py", "--action", "read"],
        "ibkr": ["ibkr_flex.py", "--reconcile"],
        "macro_au": ["macro_analysis.py", "--analyze", "--region", "ASX"],
        "macro_us": ["macro_analysis.py", "--analyze", "--region", "US"],
        "calendar_au": ["economic_calendar.py", "--calendar", "--region", "AU", "--impact", "medium", "--days", "7"],
        "calendar_us": ["economic_calendar.py", "--calendar", "--region", "US", "--impact", "high", "--days", "7"],
        "fx_aud_usd": ["market_data.py", "--fx", "AUD/USD"],
        "history": ["prior_brief.py", "--n", "10", "--state-only"],
    })
    state = a["portfolio"] or {"accounts": {}}

    ibkr = {"reconcile": a["ibkr"], "applied": None}
    if apply_ibkr and a["ibkr"] and not a["ibkr"].get("in_sync", True) and not a["ibkr"].get("error"):
        fix = run.run("ibkr_apply", ["ibkr_flex.py", "--reconcile", "--apply"])
        ibkr["applied"] = fix
        if fix and fix.get("applied"):
            state = run.run("portfolio_reread", ["portfolio_manager.py", "--action", "read"]) or state

    symbols = held_symbols(state)
    quotes = run.many({f"price:{s}": ["market_data.py", "--symbol", s] for s in symbols})
    quotes = {k.split(":", 1)[1]: v for k, v in quotes.items() if v}
    fx = a["fx_aud_usd"] or {}
    aud_usd = fx.get("rate")
    aud_per = {"AUD": 1.0, "USD": 1 / aud_usd if aud_usd else None}
    if any(acc.get("currency") == "INR" and acc.get("positions") for acc in state.get("accounts", {}).values()):
        inr = run.run("fx_aud_inr", ["market_data.py", "--fx", "AUD/INR"]) or {}
        aud_per["INR"] = 1 / inr["rate"] if inr.get("rate") else None

    pos = bc.value_positions(state, quotes, aud_per, decisions["de_minimis_pct"],
                             decisions["mover_pct"], decisions["de_minimis_mover_pct"])

    watch_syms = [s for s in decisions["exit_watch"] if s in quotes]
    jobs = {}
    for r in pos["rows"]:
        if not r["de_minimis"] or r["mover"]:
            jobs[f"news:{r['symbol']}"] = ["news_fetcher.py", "--symbol", r["symbol"], "--days", "3"]
        if r["mover"] and r["symbol"] not in watch_syms:
            jobs[f"fund:{r['symbol']}"] = ["fundamental_analysis.py", "--symbol", r["symbol"]]
    for s in watch_syms:
        jobs.update({
            f"tech_daily:{s}": ["technical_analysis.py", "--symbol", s, "--timeframe", "daily"],
            f"tech_weekly:{s}": ["technical_analysis.py", "--symbol", s, "--timeframe", "weekly"],
            f"fundamental:{s}": ["fundamental_analysis.py", "--symbol", s, "--moat-assessment"],
            f"risk:{s}": ["risk_assessment.py", "--symbol", s, "--position-size"],
            f"peers:{s}": ["peers.py", "--symbol", s],
        })
    top = pos["top"]
    if top and top["symbol"] not in watch_syms:
        jobs[f"risk:{top['symbol']}"] = ["risk_assessment.py", "--symbol", top["symbol"], "--position-size"]
    c = run.many(jobs)

    history = (a["history"] or {}).get("briefs") or []
    prior_state = history[0].get("state") if history else None

    watches = {}
    for s in watch_syms:
        data = {k: c.get(f"{k}:{s}") for k in ("tech_daily", "tech_weekly", "fundamental", "risk", "peers")}
        data["recommend"] = None
        try:
            from recommend import RecommendationEngine
            from market_registry import resolve as resolve_market
            m = resolve_market(s)
            data["recommend"] = RecommendationEngine()._generate_recommendation(
                symbol=s, region="US", default_broker=m["default_broker"], local_currency=m["currency"],
                market_data=quotes[s], technical=data["tech_daily"] or {}, fundamental=data["fundamental"] or {},
                risk=data["risk"] or {}, macro=a["macro_us"] or {}, news=c.get(f"news:{s}") or {})
            run.status["recommend"] = {"ok": True}
        except Exception as e:
            run.status["recommend"] = {"ok": False, "error": str(e)}
        row = next(r for r in pos["rows"] if r["symbol"] == s)
        watches[s] = exit_watch(s, decisions["exit_watch"][s], quotes[s], row, data, aud_per["USD"], aud_usd,
                                prior_state if s == "ACN" else None, today,
                                decisions["dividend_withholding_pct"].get(s, 0.0))

    top_risk = None
    if top:
        rk = c.get(f"risk:{top['symbol']}") or {}
        rec_pct = rk.get("recommended_position_pct")
        top_risk = {"symbol": top["symbol"], "weight_pct": top["weight_pct"], "recommended_pct": rec_pct,
                    "multiple": bc._r(top["weight_pct"] / rec_pct, 1) if rec_pct else None,
                    "verified": top["sleeve"] == "interactive_brokers"}

    for s, w in watches.items():
        e = w.get("earnings") or {}
        if e.get("date_us") and e.get("days_away") is not None and e["days_away"] <= 7:
            from earnings_review import snapshot_path
            if not snapshot_path(s, e["date_us"]).exists():
                run.run(f"earnings_snapshot:{s}", ["earnings_review.py", "--symbol", s, "--snapshot"])
            w["earnings"]["consensus_snapshot_saved"] = snapshot_path(s, e["date_us"]).exists()

    acn = watches.get("ACN")
    cont = bc.continuity(history, {
        "acn_spot": acn["spot"] if acn else None,
        "trigger": (acn or {}).get("trigger", {}).get("price") if acn and acn.get("trigger") else None,
        "analyst_mean": acn["analyst"]["mean"] if acn else None,
        "hold_test_count": acn["hold_test"]["count"] if acn else 0,
        "top_weight_pct": top["weight_pct"] if top else None,
    }, today) if acn else {"cold_start": not history}

    stale = bc.betashares_staleness(state, today, decisions["betashares_stale_days"])
    rec_ibkr = ibkr["reconcile"] or {}
    actions = []
    if stale and stale["nudge"]:
        actions.append({"kind": "betashares_reimport", "detail": stale["reason"],
                        "command": "python3 scripts/betashares_import.py --reconcile --csv <export.csv>"})
    if ibkr["applied"] and ibkr["applied"].get("apply_blocked"):
        actions.append({"kind": "ibkr_apply_blocked", "detail": ibkr["applied"]["apply_blocked"]})
    failed = {k: v for k, v in run.status.items() if not v.get("ok")}

    movers = []
    for r in pos["rows"]:
        if r["mover"]:
            movers.append({**r, "news": news_digest(c.get(f"news:{r['symbol']}")),
                           "fundamental": (c.get(f"fund:{r['symbol']}") or {}).get("etf_data")
                           or (c.get(f"fund:{r['symbol']}") or {}).get("fundamentals")})
    news = {r["symbol"]: news_digest(c.get(f"news:{r['symbol']}")) for r in pos["rows"] if f"news:{r['symbol']}" in c}
    no_coverage = sorted(s for s, n in news.items() if n["coverage"] == "none")

    out = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "seconds": round(time.time() - started, 1),
        "decisions": decisions,
        "fx": {"aud_usd": aud_usd, "as_of": fx.get("as_of"), "source": fx.get("source")},
        "positions": pos,
        "movers": movers,
        "news": news,
        "no_news_coverage": no_coverage,
        "exit_watch": watches,
        "top_holding_vs_recommended": top_risk,
        "trust": {
            "ibkr": {k: rec_ibkr.get(k) for k in ("in_sync", "drift_count", "drifts", "missing_in_state",
                                                  "missing_in_ibkr", "cash", "untracked_cash_other_currencies",
                                                  "nav_total_base", "from_date", "to_date", "error",
                                                  "not_configured", "token_expired")},
            "ibkr_apply": ibkr["applied"],
            "betashares": stale,
            "hand_maintained": [s for s in ("betashares", "stake", "zerodha")],
            "stake_in_state_file": "stake" in state.get("accounts", {}),
        },
        "macro": {"AU": macro_digest(a["macro_au"]), "US": macro_digest(a["macro_us"])},
        "calendar": {"AU": (a["calendar_au"] or {}).get("economic_calendar"),
                     "US": (a["calendar_us"] or {}).get("economic_calendar")},
        "continuity": cont,
        "action_items": actions,
        "data_failures": failed,
        "data_status": run.status,
    }
    thesis = json.loads(THESIS_FILE.read_text()) if THESIS_FILE.exists() else {}
    out["thesis"] = bc.evaluate_thesis(thesis, out)
    for sym, t in out["thesis"].items():
        if t["breached"]:
            out["action_items"].append({"kind": "thesis_check", "symbol": sym, "detail": t["breached"],
                                        "draft": t["status"].startswith("draft")})
    try:
        from decision_log import load as load_log
        log = load_log()
    except Exception:
        log = []
    out["decisions_due"] = bc.decisions_due(log, today)
    out["plan"] = bc.plan_check(decisions.get("plan"), pos)
    out["plan"]["espp_policy"] = (decisions.get("plan") or {}).get("espp_policy")
    out["plan"]["marginal_tax_rate"] = (decisions.get("plan") or {}).get("marginal_tax_rate")
    out["lot_plan"] = {}
    try:
        import lots as L
        all_lots = L.load_lots()["lots"]
        for s, w in watches.items():
            mine = [l for l in all_lots if l["symbol"] == s]
            if not mine:
                continue
            fx_now = aud_usd if mine[0]["currency"] == "USD" else 1.0
            sell = lambda l, w=w, fx_now=fx_now: {k: v for k, v in L.lot_outcome(l, w["spot"], fx_now, today).items()  # noqa: E731
                                                  if k in ("capital_gain_aud", "taxable_gain_aud", "broker_profit",
                                                           "discount_applies")}
            rows = bc.lot_intents(mine, w["shares"], today, sell)
            out["lot_plan"][s] = rows
            for r in rows:
                if r["status"] in ("due under your rule", "hold period reached"):
                    out["action_items"].append({"kind": "lot_intent", "symbol": s, "lot": r["id"],
                                                "detail": f"{r['status']}: {r['action']} ({r['quantity']:g} shares) — {r['why']}"})
    except Exception as e:
        out["lot_plan"] = {"error": str(e)}
    for s, w in watches.items():
        last = (w.get("earnings") or {}).get("last_report_date")
        if last and 0 <= (today - date.fromisoformat(last)).days <= 3:
            out["action_items"].append({"kind": "results_review", "symbol": s, "detail":
                                        f"results reported {last}; run the '{s} results review' task if it hasn't run"})
    for d in out["decisions_due"]:
        out["action_items"].append({"kind": "decision_review_due", "id": d["id"], "detail": d.get("rationale")})
    out["state_block"] = bc.state_block(state_fields(out))
    return out


def state_fields(o: Dict) -> Dict:
    acn = o["exit_watch"].get("ACN") or {}
    z, hold, lt = acn.get("zone") or {}, acn.get("hold_test") or {}, acn.get("long_term") or {}
    eps = (lt.get("eps_path") or [{}])[-1] if lt else {}
    an, tax, e = acn.get("analyst") or {}, acn.get("tax") or {}, acn.get("earnings") or {}
    ra = an.get("recent_actions") or {}
    mix = (an.get("rating_mix") or {}).get("now") or {}
    sl = o["positions"]["sleeves"]
    top = o["positions"]["top"] or {}
    vs_peers = (acn.get("valuation") or {}).get("vs_peers", {}).get("forward_pe") or {}
    return {
        "date": o["date"],
        "acn_spot": acn.get("spot"), "acn_change_pct": acn.get("change_pct"),
        "acn_analyst_mean": bc._r(an.get("mean")), "acn_analyst_high": bc._r(an.get("high")),
        "acn_exit_zone_low": z.get("low"), "acn_exit_zone_high": z.get("high"),
        "acn_span_low": z.get("span_low"), "acn_span_high": z.get("span_high"),
        "acn_valuation_ceiling": z.get("valuation_ceiling"),
        "acn_tested_levels": ",".join(str(x) for x in z.get("tested_levels", [])),
        "acn_recommend": (acn.get("recommend") or {}).get("action"),
        "acn_earnings_date": e.get("date_us"),
        "acn_far_fy_end": eps.get("fiscal_year_end"), "acn_far_fy_eps": eps.get("avg"),
        "acn_far_fy_eps_rev90d_pct": lt.get("far_eps_revision_90d_pct"),
        "acn_lt_value_current_pe": (lt.get("at_current_pe") or {}).get("value"),
        "acn_lt_value_hist_pe": (lt.get("at_historical_median_pe") or {}).get("value"),
        "acn_hist_pe_median": lt.get("historical_pe_median"),
        "acn_fwd_pe_vs_peers_pct": vs_peers.get("vs_median_pct"),
        "acn_buy_share_pct": mix.get("buy_share_pct"),
        "acn_target_raises_30d": ra.get("target_raises"), "acn_target_cuts_30d": ra.get("target_cuts"),
        "acn_earnings_median_move_pct": (e.get("typical_move") or {}).get("pct"),
        "acn_lot_quantity": tax.get("lot_quantity"),
        "acn_first_discount_date": tax.get("first_discount_date"),
        "acn_taxable_gain_trigger_now_aud": (tax.get("trigger") or {}).get("taxable_now_aud"),
        "acn_taxable_gain_trigger_discount_aud": (tax.get("trigger") or {}).get("taxable_at_first_discount_aud"),
        "hold_test": f"{hold['count']}/4" if hold else None,
        "hold_test_items": hold.get("state_items"),
        "portfolio_total_aud": o["positions"]["total_aud"],
        "top_holding": top.get("symbol"), "top_weight_pct": top.get("weight_pct"),
        "sleeve_betashares_aud": sl.get("betashares", {}).get("value_aud"),
        "sleeve_stake_aud": sl.get("stake", {}).get("value_aud") if sl.get("stake", {}).get("in_state_file") else None,
        "sleeve_ibkr_aud": sl.get("interactive_brokers", {}).get("value_aud"),
        "sleeve_zerodha_aud": sl.get("zerodha", {}).get("value_aud"),
        "fx_aud_usd": o["fx"]["aud_usd"],
        "betashares_last_updated": (o["trust"]["betashares"] or {}).get("oldest_update"),
        "ibkr_in_sync": o["trust"]["ibkr"].get("in_sync"),
        "acn_thesis_breaches": ",".join((o.get("thesis") or {}).get("ACN", {}).get("breached", [])) or "none",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Gather and compute everything for the daily brief")
    ap.add_argument("--apply-ibkr", action="store_true", help="Correct IBKR drift (guarded --apply)")
    args = ap.parse_args()
    out = build(apply_ibkr=args.apply_ibkr)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    compact = {k: v for k, v in out.items() if k != "data_status"}
    for w in compact["exit_watch"].values():
        w.pop("tax_detail", None)
    print(json.dumps(compact, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
