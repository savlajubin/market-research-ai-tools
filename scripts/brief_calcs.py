"""
Pure calculations behind the daily brief.

Every number the brief reports is computed here from data the engine has
already gathered, so the writing step never does arithmetic and the same
inputs always give the same output. No network, no file access.
"""

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

DISTRIBUTION_MONTHS = (1, 4, 7, 10)
DISTRIBUTION_REINVESTED_BY_DAY = 20
ZONE_TOLERANCE = 0.02
LEVEL_MATCH = 0.005
VALUATION_SHIFT = 0.05


def _r(x, n=2):
    return None if x is None else round(float(x), n)


def pct_change(frm: float, to: float) -> Optional[float]:
    return _r((to / frm - 1) * 100) if frm else None


# ── Positions and exposure ───────────────────────────────────────

def value_positions(state: Dict, quotes: Dict[str, Dict], aud_per: Dict[str, float],
                    de_minimis_pct: float, mover_pct: float, de_minimis_mover_pct: float) -> Dict:
    """Value every held position in AUD at live prices.

    quotes: symbol -> market_data output; aud_per: currency -> AUD per unit."""
    rows, unpriced = [], []
    for account, acc in state.get("accounts", {}).items():
        ccy = acc.get("currency", "AUD")
        for p in acc.get("positions", []):
            qty = p.get("quantity") or 0
            if qty <= 0:
                continue
            q = quotes.get(p["symbol"]) or {}
            price, rate = q.get("price"), aud_per.get(ccy)
            if price is None or rate is None:
                unpriced.append(p["symbol"])
                continue
            rows.append({
                "symbol": p["symbol"], "sleeve": account, "currency": ccy, "quantity": qty,
                "price": price, "as_of_date": q.get("as_of_date"), "change_pct": q.get("change_pct"),
                "value_local": _r(qty * price), "value_aud": _r(qty * price * rate),
                "avg_cost": p.get("avg_cost_per_share"), "last_updated": (p.get("last_updated") or "")[:10],
            })
    total = sum(r["value_aud"] for r in rows)
    for r in rows:
        r["weight_pct"] = _r(r["value_aud"] / total * 100) if total else None
        r["de_minimis"] = r["weight_pct"] is not None and r["weight_pct"] < de_minimis_pct
        threshold = de_minimis_mover_pct if r["de_minimis"] else mover_pct
        r["mover"] = r["change_pct"] is not None and abs(r["change_pct"]) > threshold
        r["sub_dollar"] = r["price"] < 1
    rows.sort(key=lambda r: -r["value_aud"])

    sleeves = {}
    for account in list(state.get("accounts", {})) + ["stake"]:
        v = sum(r["value_aud"] for r in rows if r["sleeve"] == account)
        sleeves[account] = {"value_aud": _r(v), "weight_pct": _r(v / total * 100) if total else None,
                            "in_state_file": account in state.get("accounts", {})}
    cash_notes = []
    for account, acc in state.get("accounts", {}).items():
        rate = aud_per.get(acc.get("currency", "AUD"))
        cash_aud = (acc.get("cash") or 0) * (rate or 0)
        if cash_aud > 100:
            cash_notes.append({"sleeve": account, "cash": acc.get("cash"), "currency": acc.get("currency"),
                               "cash_aud": _r(cash_aud)})
    return {"rows": rows, "total_aud": _r(total), "sleeves": sleeves, "unpriced": unpriced,
            "cash_materially_above_zero": cash_notes, "top": rows[0] if rows else None}


def betashares_staleness(state: Dict, today: date, stale_days: int) -> Optional[Dict]:
    acc = state.get("accounts", {}).get("betashares")
    if not acc or not acc.get("positions"):
        return None
    dates = [p["last_updated"][:10] for p in acc["positions"] if p.get("last_updated")]
    if not dates:
        return {"oldest_update": None, "nudge": True, "reason": "no update dates recorded"}
    oldest = date.fromisoformat(min(dates))
    age = (today - oldest).days
    passed = []
    d = oldest
    while d <= today:
        for m in DISTRIBUTION_MONTHS:
            reinvested = date(d.year, m, DISTRIBUTION_REINVESTED_BY_DAY)
            if oldest < reinvested <= today and reinvested.isoformat() not in passed:
                passed.append(reinvested.isoformat())
        d = date(d.year + 1, 1, 1)
    reasons = []
    if age > stale_days:
        reasons.append(f"{age} days old (over {stale_days})")
    if passed:
        reasons.append(f"distribution reinvested around {passed[0]} since the last import")
    return {"oldest_update": oldest.isoformat(), "age_days": age,
            "last_import_through": acc.get("last_import_through"),
            "distributions_since": passed, "nudge": bool(reasons), "reason": "; ".join(reasons) or None}


# ── ACN: levels, zone, hysteresis ────────────────────────────────

def tested_above(tech: Dict, spot: float) -> List[Dict]:
    levels = (tech or {}).get("levels", {}).get("tested_resistance", []) or []
    return sorted((l for l in levels if l.get("price", 0) > spot), key=lambda l: l["price"])


def valuation_ceiling(spot: float, trailing_pe: Optional[float], forward_pe: Optional[float]) -> Optional[float]:
    if not (trailing_pe and forward_pe):
        return None
    return _r(spot * trailing_pe / forward_pe)


def exit_zone_candidate(spot: float, daily: Dict, weekly: Dict, mean: Optional[float],
                        high: Optional[float], val_ceiling: Optional[float]) -> Dict:
    """Bounds come only from tested overhead levels and the analyst mean /
    high. The valuation read and the analyst high corroborate."""
    tested = tested_above(daily, spot)
    if mean and mean > spot:
        low, low_basis = mean, "analyst mean"
        low_level = None
    elif tested:
        low, low_basis = tested[0]["price"], f"tested resistance ({tested[0]['touches']} touches)"
        low_level = tested[0]["price"]
    else:
        low, low_basis, low_level = None, None, None

    high_bound, high_basis, high_level = None, None, None
    if low is not None:
        above = [l for l in tested if l["price"] > low * (1 + LEVEL_MATCH) and (not high or l["price"] <= high)]
        strong = [l for l in above if l["touches"] >= 3]
        pick = strong[0] if strong else (above[0] if above else None)
        if pick:
            high_bound, high_level = pick["price"], pick["price"]
            high_basis = f"tested resistance ({pick['touches']} touches, last {pick['last_touch']})"
        elif high and high > low:
            high_bound, high_basis = high, "analyst high (no tested level between)"

    weekly_confirms = []
    if low is not None and high_bound is not None:
        for l in tested_above(weekly, spot):
            if low * (1 - 0.01) <= l["price"] <= high_bound * (1 + 0.01):
                weekly_confirms.append({"price": l["price"], "touches": l["touches"]})

    reads = [x for x in (low, high_bound, mean, high, val_ceiling) if x]
    span = (min(reads), max(reads)) if reads else (None, None)
    unclear = low is None or high_bound is None or (val_ceiling is not None and low and val_ceiling < low * 0.95)
    corroboration = None
    if val_ceiling and high_bound:
        corroboration = ("conservative" if val_ceiling > high_bound
                         else "stretched" if val_ceiling < (low or high_bound) else "consistent")
    return {
        "low": _r(low), "high": _r(high_bound), "low_basis": low_basis, "high_basis": high_basis,
        "low_level": low_level, "high_level": high_level,
        "weekly_confirms": weekly_confirms, "span_low": _r(span[0]), "span_high": _r(span[1]),
        "valuation_ceiling": val_ceiling, "analyst_mean": mean, "analyst_high": high,
        "corroboration": corroboration, "unclear": unclear,
        "clear_air_above": bool((daily or {}).get("levels", {}).get("clear_air_above")),
        "tested_levels": [l["price"] for l in tested],
    }


def _side(x: float, level: float) -> int:
    return 1 if x > level else (-1 if x < level else 0)


def _near(a: float, b: float, tol: float = LEVEL_MATCH) -> bool:
    return abs(a - b) <= abs(b) * tol


def apply_hysteresis(cand: Dict, spot: float, prior: Optional[Dict]) -> Dict:
    """Keep the prior zone unless a named trigger fired."""
    if not prior or prior.get("acn_exit_zone_low") is None or prior.get("acn_exit_zone_high") is None:
        return {**cand, "status": "new", "triggers": [], "candidate": None}
    p_low, p_high = float(prior["acn_exit_zone_low"]), float(prior["acn_exit_zone_high"])
    p_spot = prior.get("acn_spot")
    triggers = []
    if p_spot is not None:
        for name, lvl in (("lower", p_low), ("upper", p_high)):
            if _side(float(p_spot), lvl) != _side(spot, lvl):
                triggers.append(f"price crossed the prior {name} bound (${lvl:.2f})")
    prior_levels = [float(x) for x in str(prior.get("acn_tested_levels", "")).split(",") if x.strip()]
    for lvl in (p_low, p_high):
        rested = any(_near(lvl, pl) for pl in prior_levels)
        if rested and not any(_near(lvl, t) for t in cand["tested_levels"]) and spot > lvl:
            triggers.append(f"tested level ${lvl:.2f} under a bound was taken out")
    if prior_levels:
        for t in cand["tested_levels"]:
            if spot <= t <= p_high and not any(_near(t, pl) for pl in prior_levels):
                triggers.append(f"new tested level ${t:.2f} inside or below the zone")
    for key, label in (("acn_analyst_mean", "analyst mean"), ("acn_analyst_high", "analyst high")):
        now = cand["analyst_mean"] if key == "acn_analyst_mean" else cand["analyst_high"]
        if prior.get(key) is not None and now is not None and abs(float(prior[key]) - now) >= 0.01:
            triggers.append(f"{label} changed ${float(prior[key]):.2f} → ${now:.2f}")
    if prior.get("acn_valuation_ceiling") and cand["valuation_ceiling"]:
        shift = cand["valuation_ceiling"] / float(prior["acn_valuation_ceiling"]) - 1
        if abs(shift) > VALUATION_SHIFT:
            triggers.append(f"valuation read moved {shift * 100:+.1f}%")

    within = (cand["low"] is not None and cand["high"] is not None
              and _near(cand["low"], p_low, ZONE_TOLERANCE) and _near(cand["high"], p_high, ZONE_TOLERANCE))
    if triggers and cand["low"] is not None and cand["high"] is not None:
        status = "unchanged" if (cand["low"] == p_low and cand["high"] == p_high) else "moved"
        return {**cand, "status": status, "triggers": triggers, "prior": [p_low, p_high], "candidate": None}
    out = {**cand, "low": p_low, "high": p_high, "status": "unchanged", "triggers": [],
           "prior": [p_low, p_high]}
    out["candidate"] = None if within else [cand["low"], cand["high"]]
    if not within:
        out["note"] = "today's derivation differs by more than 2% but no trigger fired, so the prior zone stands"
    return out


def zone_position(spot: float, low: Optional[float], high: Optional[float]) -> Optional[str]:
    if low is None or high is None:
        return None
    return "below" if spot < low else ("above" if spot > high else "inside")


# ── ACN: money at a price ────────────────────────────────────────

def at_price(level: float, spot: float, shares: float, avg_cost: float, aud_per_usd: float) -> Dict:
    profit = (level - avg_cost) * shares
    return {"price": _r(level), "distance_usd": _r(level - spot), "distance_pct": pct_change(spot, level),
            "reached": spot >= level, "profit_usd": _r(profit), "profit_aud": _r(profit * aud_per_usd)}


def trigger_scope(trigger: Dict, lot_list: List[Dict], held_shares: float, today: date) -> Dict:
    """Which held shares a sell trigger covers today. `excludes_lots` maps a
    lot id to the date until which the trigger does not apply to it."""
    excluded = []
    for lot_id, until in (trigger.get("excludes_lots") or {}).items():
        lot = next((l for l in lot_list if l["id"] == lot_id), None)
        if lot and today.isoformat() < until:
            excluded.append({"lot": lot_id, "quantity": lot["quantity"], "until": until})
    ids = {e["lot"] for e in excluded}
    others = [l for l in lot_list if l["id"] not in ids]
    qty = sum(l["quantity"] for l in others)
    return {"in_scope_shares": max(0.0, held_shares - sum(e["quantity"] for e in excluded)),
            "excluded": excluded,
            "in_scope_avg_cost": _r(sum(l["quantity"] * l["purchase_price"] for l in others) / qty, 4) if qty else None}


def hold_test(spot: float, earnings_date: Optional[str], horizon: str, mean: Optional[float],
              daily: Dict, weekly: Dict, recommend_action: Optional[str]) -> Dict:
    sma200 = (daily or {}).get("indicators", {}).get("sma_200")
    w_hist = (weekly or {}).get("indicators", {}).get("macd", {}).get("histogram")
    items = {
        "catalyst": bool(earnings_date and earnings_date <= horizon),
        "below_mean": bool(mean and spot < mean),
        "trend": bool((sma200 and spot > sma200) or (w_hist is not None and w_hist > 0)),
        "recommend": bool(recommend_action and recommend_action.upper() != "AVOID"),
    }
    n = sum(items.values())
    return {"count": n, "of": 4, "met": n >= 3, "items": items,
            "detail": {"earnings_date": earnings_date, "horizon": horizon, "analyst_mean": mean,
                       "sma200": sma200, "weekly_macd_hist": w_hist, "recommend": recommend_action},
            "state_items": ",".join(f"{k}={'yes' if v else 'no'}" for k, v in items.items())}


def trend_words(spot: float, daily: Dict, weekly: Dict) -> Dict:
    ind = (daily or {}).get("indicators", {})
    sma50, sma200, rsi = ind.get("sma_50"), ind.get("sma_200"), ind.get("rsi_14")
    d_hist = ind.get("macd", {}).get("histogram")
    w = (weekly or {}).get("indicators", {})
    w_unusable = w.get("sma_50") is not None and w.get("sma_50") == w.get("sma_200")
    return {
        "vs_sma50": None if sma50 is None else ("above" if spot > sma50 else "below"),
        "vs_sma200": None if sma200 is None else ("above" if spot > sma200 else "below"),
        "sma50": sma50, "sma200": sma200,
        "momentum_daily": None if d_hist is None else ("improving" if d_hist > 0 else "fading"),
        "momentum_weekly": None if w.get("macd", {}).get("histogram") is None
        else ("positive" if w["macd"]["histogram"] > 0 else "negative"),
        "stretch": None if rsi is None else ("overbought" if rsi > 70 else "oversold" if rsi < 30 else "normal"),
        "weekly_vs_long_average": None if w_unusable or w.get("sma_200") is None
        else ("above" if spot > w["sma_200"] else "below"),
    }


def long_term_view(fund: Dict, spot: float, shares: float, avg_cost: float, aud_per_usd: float) -> Optional[Dict]:
    lt = (fund or {}).get("long_term")
    if not lt:
        return None
    vals = lt.get("value_at_far_eps", {})
    out = {"eps_path": lt.get("eps_consensus"), "far_eps_revision_90d_pct": lt.get("eps_revision_90d_pct"),
           "ltg_5y_pct": lt.get("ltg_5y_pct"), "far_fiscal_year_end": vals.get("far_fiscal_year_end")}
    for key in ("at_current_pe", "at_historical_median_pe"):
        v = vals.get(key)
        if v:
            out[key] = {"pe": v["pe"], "value": v["avg"], **at_price(v["avg"], spot, shares, avg_cost, aud_per_usd)}
    hp = lt.get("historical_pe") or {}
    years = hp.get("by_fiscal_year") or []
    if years and hp.get("median"):
        latest = years[-1]["pe"]
        out["historical_pe_median"] = hp["median"]
        out["latest_fy_pe"] = latest
        out["multiple_compressed"] = latest < hp["median"] * 0.8
    return out


def earnings_context(fund: Dict, spot: float, trigger: Optional[float], zone_low: Optional[float]) -> Optional[Dict]:
    e = (fund or {}).get("earnings") or {}
    nxt, reaction = e.get("next") or {}, e.get("reaction") or {}
    if not nxt:
        return None
    recent = e.get("recent_quarters") or []
    out = {**nxt, "beat_count": e.get("beat_count"), "quarters_counted": e.get("quarters_counted"),
           "median_surprise_pct": e.get("median_surprise_pct"),
           "last_surprise_pct": recent[0].get("surprise_pct") if recent else None,
           "last_report_date": recent[0].get("date") if recent else None}
    m = reaction.get("median_abs_move_pct")
    if m is not None:
        move = spot * m / 100
        out["typical_move"] = {
            "pct": m, "usd": _r(move), "down_to": _r(spot - move), "up_to": _r(spot + move),
            "largest_drop_pct": reaction.get("largest_drop_pct"), "largest_rise_pct": reaction.get("largest_rise_pct"),
            "reaches_trigger": bool(trigger and spot - move <= trigger < spot),
            "reaches_zone": bool(zone_low and spot + move >= zone_low > spot),
        }
    return out


def dividend_soon(fund: Dict, shares: float, today: date, withholding_pct: float, days: int = 14) -> Optional[Dict]:
    d = (fund or {}).get("dividends") or {}
    pay = d.get("last_or_next_payment_date")
    if not pay or not d.get("annual_rate"):
        return None
    pay_date = date.fromisoformat(str(pay)[:10])
    if not (today <= pay_date <= today + timedelta(days=days)):
        return None
    gross = d["annual_rate"] / 4 * shares
    return {"payment_date": pay_date.isoformat(), "gross_usd": _r(gross),
            "net_usd": _r(gross * (1 - withholding_pct / 100)), "withholding_pct": withholding_pct}


def tax_summary(lots_report: Dict, trigger: Optional[float], spot: float) -> Optional[Dict]:
    if not lots_report or "error" in lots_report:
        return None
    first = (lots_report.get("discount_eligible_dates") or [None])[0]

    def pick(d, p):
        for s in lots_report["scenarios"]:
            if s["sale_date"] == d and abs(s["sale_price"] - p) < 0.005:
                return s["totals"]
        return None

    today_s = lots_report["scenarios"][0]["sale_date"] if lots_report.get("scenarios") else None
    out = {"first_discount_date": first,
           "days_until_first_discount": None,
           "cgt_reform_date": lots_report.get("cgt_reform_date"),
           "quantity_mismatch": lots_report.get("quantity_mismatch"),
           "lot_quantity": lots_report.get("lot_quantity"),
           "fx_now": lots_report.get("fx_now", {}).get("rate")}
    if first and today_s:
        out["days_until_first_discount"] = (date.fromisoformat(first) - date.fromisoformat(today_s)).days
    for label, price in (("trigger", trigger), ("spot", spot)):
        if price is None:
            continue
        now, later = pick(today_s, price), pick(first, price) if first else None
        out[label] = {"price": price,
                      "capital_gain_now_aud": now and now["capital_gain_aud"],
                      "taxable_now_aud": now and now["taxable_gain_aud"],
                      "taxable_at_first_discount_aud": later and later["taxable_gain_aud"]}
    return out


# ── Continuity ───────────────────────────────────────────────────

def persistence(history: List[Dict], test) -> int:
    """Consecutive prior briefs (newest first) for which test(state) holds."""
    n = 0
    for h in history:
        s = h.get("state") or {}
        try:
            ok = test(s)
        except (TypeError, ValueError, KeyError):
            ok = False
        if not ok:
            break
        n += 1
    return n


def continuity(history: List[Dict], today: Dict, today_date: date) -> Dict:
    if not history:
        return {"cold_start": True}
    prior = history[0]
    ps = prior.get("state") or {}
    age = (today_date - date.fromisoformat(prior["date"])).days
    out = {"cold_start": False, "prior_date": prior["date"], "age_days": age,
           "say_since": "yesterday" if age == 1 else f"since the brief of {prior['date']}",
           "prior_has_state": bool(ps), "prior_filepath": prior.get("filepath")}
    if not ps:
        return out
    spot = today["acn_spot"]
    out["acn_spot_prior"] = ps.get("acn_spot")
    out["acn_spot_change_pct"] = pct_change(float(ps["acn_spot"]), spot) if ps.get("acn_spot") else None
    trig = today.get("trigger")
    if trig:
        above_now = spot >= trig
        out["above_trigger"] = {"now": above_now,
                                "prior_runs_same": persistence(history, lambda s: (float(s["acn_spot"]) >= trig) == above_now)}
    if today.get("analyst_mean"):
        below_now = spot < today["analyst_mean"]
        out["below_mean"] = {"now": below_now,
                             "prior_runs_same": persistence(history, lambda s: (float(s["acn_spot"]) < float(s["acn_analyst_mean"])) == below_now)}
    ht = f"{today['hold_test_count']}/4"
    out["hold_test"] = {"now": ht, "prior": ps.get("hold_test"),
                        "prior_runs_same": persistence(history, lambda s: s.get("hold_test") == ht)}
    out["zone"] = {"prior": [ps.get("acn_exit_zone_low"), ps.get("acn_exit_zone_high")],
                   "prior_runs_same": persistence(history, lambda s: [s.get("acn_exit_zone_low"), s.get("acn_exit_zone_high")]
                                                  == [ps.get("acn_exit_zone_low"), ps.get("acn_exit_zone_high")])}
    if ps.get("top_weight_pct") is not None and today.get("top_weight_pct") is not None:
        out["top_weight_change_pp"] = _r(today["top_weight_pct"] - float(ps["top_weight_pct"]))
    lost = []
    for key in ("acn_exit_zone_low", "acn_exit_zone_high"):
        lvl = ps.get(key)
        if lvl is not None and ps.get("acn_spot") is not None:
            if _side(float(ps["acn_spot"]), float(lvl)) != _side(spot, float(lvl)):
                lost.append({"level": float(lvl), "named_as": key.replace("acn_", "").replace("_", " "),
                             "direction": "crossed up" if spot > float(lvl) else "crossed down"})
    out["levels_crossed_since_prior"] = lost
    return out


# ── State block ──────────────────────────────────────────────────

def state_block(fields: Dict) -> str:
    lines = ["<!-- BRIEF-STATE"]
    for k, v in fields.items():
        if v is None or v == "":
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        lines.append(f"{k}: {v}")
    lines.append("-->")
    return "\n".join(lines)


# ── Thesis checks and decision log ───────────────────────────────

_OPS = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def resolve(doc: Dict, dotted: str):
    cur = doc
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def evaluate_thesis(thesis: Dict, engine_out: Dict) -> Dict:
    """Check each kill criterion against the engine output. A criterion is
    {id, text, path, op, value}; `path` is a dotted path into engine_out."""
    out = {}
    for symbol, t in (thesis or {}).items():
        checks = []
        for c in t.get("kill_criteria", []):
            actual = resolve(engine_out, c["path"])
            if actual is None:
                status = "no data"
            else:
                try:
                    status = "breached" if _OPS[c["op"]](actual, c["value"]) else "holds"
                except TypeError:
                    status = "no data"
            checks.append({"id": c["id"], "text": c["text"], "actual": actual, "status": status})
        out[symbol] = {"status": t.get("status", "draft"), "statement": t.get("statement"),
                       "checks": checks, "breached": [c["id"] for c in checks if c["status"] == "breached"]}
    return out


def decisions_due(entries: List[Dict], today: date) -> List[Dict]:
    return [e for e in entries if e.get("review_on") and e["review_on"] <= today.isoformat()
            and not e.get("reviewed")]


def plan_check(plan: Optional[Dict], positions: Dict) -> Dict:
    """Actual weights against the investment plan in data/decisions.json.
    Unset fields are reported as such rather than assumed."""
    plan = plan or {}
    rows = {r["symbol"]: r for r in positions.get("rows", [])}
    out = {"set": {k: plan.get(k) is not None for k in
                   ("targets_pct", "max_single_stock_pct", "espp_policy", "marginal_tax_rate")}}
    targets = plan.get("targets_pct") or {}
    if targets:
        drift = []
        for sym, target in targets.items():
            actual = (rows.get(sym) or {}).get("weight_pct") or 0.0
            drift.append({"symbol": sym, "target_pct": target, "actual_pct": actual,
                          "drift_pp": _r(actual - target)})
        out["drift"] = sorted(drift, key=lambda d: -abs(d["drift_pp"]))
        out["untargeted"] = sorted(s for s in rows if s not in targets)
    cap = plan.get("max_single_stock_pct")
    if isinstance(cap, (int, float)):
        out["over_single_stock_cap"] = [{"symbol": s, "weight_pct": r["weight_pct"], "cap_pct": cap}
                                        for s, r in rows.items()
                                        if not s.endswith(".AX") and (r.get("weight_pct") or 0) > cap]
    return out


def lot_intents(lot_list: List[Dict], held_qty: float, today: date, outcome=None) -> List[Dict]:
    """Where each lot stands against the intent the user set for it.
    `outcome(lot)` optionally returns the lot's sale outcome at today's price."""
    total = sum(l["quantity"] for l in lot_list)
    arrived = held_qty is not None and held_qty >= total - 1e-6
    out = []
    for l in lot_list:
        intent = l.get("intent") or {}
        row = {"id": l["id"], "quantity": l["quantity"], "acquired": l["acquired"],
               "action": intent.get("action"), "why": intent.get("why")}
        if intent.get("action") == "hold" and intent.get("until"):
            left = (date.fromisoformat(intent["until"]) - today).days
            row.update({"until": intent["until"], "days_left": max(left, 0),
                        "status": "hold period reached" if left <= 0 else "holding"})
        elif intent.get("action") == "sell_after_transfer":
            row["status"] = "due under your rule" if arrived else "waiting for the transfer to arrive"
        else:
            row["status"] = "no intent set"
        if outcome:
            row["if_sold_today"] = outcome(l)
        out.append(row)
    return out
