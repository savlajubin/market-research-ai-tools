"""Scenario maths, look-through, thesis checks, decision log, results review."""
from datetime import date

import pytest

import brief_calcs as bc
import scenarios as sc
from decision_log import review_entry
from earnings_review import revisions_since
from lookthrough import aggregate, expand

LOTS = [{"id": "A", "symbol": "XYZ", "quantity": 10, "currency": "USD", "acquired": "2026-05-01",
         "purchase_price": 85.0, "cgt_cost_per_share": 100.0, "fx_at_acquisition": 0.70}]
SCEN = [{"name": "bull", "probability": 0.5, "price": 150.0}, {"name": "bear", "probability": 0.5, "price": 90.0}]


def test_sell_now_vs_hold_expected_values():
    r = sc.compare(LOTS, 120.0, 0.60, date(2026, 12, 15), date(2027, 5, 3), SCEN, [0.5], 0.39)
    s = r["strategies"]
    assert s["sell_now"]["expected_proceeds_aud"] == 2000.0
    assert s["hold"]["expected_proceeds_aud"] == 2000.0            # (2500 + 1500) / 2
    assert s["hold"]["expected_taxable_gain_aud"] < s["sell_now"]["expected_taxable_gain_aud"]  # discount
    assert s["hold"]["worst_proceeds_aud"] == 1500.0
    assert s["trim_50pct_now"]["expected_proceeds_aud"] == 2000.0
    assert r["probability_weighted_price"] == 120.0


def test_break_even_is_spot_pre_tax_and_lower_after_tax_with_discount():
    pre = sc.compare(LOTS, 120.0, 0.60, date(2026, 12, 15), date(2027, 5, 3), SCEN, [], None)
    post = sc.compare(LOTS, 120.0, 0.60, date(2026, 12, 15), date(2027, 5, 3), SCEN, [], 0.39)
    assert pre["break_even_hold_price"] == pytest.approx(120.0, abs=0.01)
    assert post["break_even_hold_price"] < 120.0


def test_probabilities_must_sum_to_one():
    with pytest.raises(ValueError):
        sc.compare(LOTS, 120.0, 0.6, date(2026, 12, 15), date(2027, 5, 3), SCEN[:1], [], None)


def test_lookthrough_expands_fund_of_funds_and_finds_overlap():
    holdings = {"FOF.AX": {"WORLD.AX": 0.5, "BOND.AX": 0.2}, "WORLD.AX": {"AAPL": 0.05, "NVDA": 0.04},
                "TECH.AX": {"NVDA": 0.10, "AAPL": 0.08}, "NVDA": None, "BOND.AX": None}
    pieces = (expand("FOF.AX", 1000.0, holdings) + expand("TECH.AX", 500.0, holdings)
              + expand("NVDA", 100.0, holdings))
    agg = aggregate(pieces, 1600.0)
    nvda = next(r for r in agg["top"] if r["symbol"] == "NVDA")
    assert nvda["value_aud"] == pytest.approx(1000 * 0.5 * 0.04 + 500 * 0.10 + 100)
    assert set(nvda["via"]) == {"FOF.AX", "TECH.AX", "direct"}
    assert "NVDA" in [r["symbol"] for r in agg["in_two_or_more_funds"]]
    assert agg["covered_pct"] == pytest.approx((20 + 25 + 200 + 50 + 40 + 100) / 1600 * 100, abs=0.1)


def test_thesis_checks():
    thesis = {"ACN": {"status": "draft", "kill_criteria": [
        {"id": "a", "text": "", "path": "x.rev", "op": "<", "value": -3},
        {"id": "b", "text": "", "path": "x.trend", "op": "==", "value": "below"},
        {"id": "c", "text": "", "path": "x.missing", "op": ">", "value": 1}]}}
    r = bc.evaluate_thesis(thesis, {"x": {"rev": -4.2, "trend": "above"}})["ACN"]
    assert [c["status"] for c in r["checks"]] == ["breached", "holds", "no data"]
    assert r["breached"] == ["a"]


def test_decisions_due_and_review():
    log = [{"id": "1", "date": "2026-11-17", "review_on": "2027-05-03"},
           {"id": "2", "date": "2026-10-08", "review_on": "2026-12-01"},
           {"id": "3", "date": "2026-10-08", "review_on": "2026-12-01", "reviewed": "2026-12-02"}]
    assert [d["id"] for d in bc.decisions_due(log, date(2026, 12, 15))] == ["2"]
    r = review_entry({"id": "1", "date": "2026-10-08", "action": "set-level", "price": 200.0}, 230.0,
                     date(2026, 12, 15))
    assert r["change_since_pct"] == 15.0 and r["days_since"] == 68


def test_consensus_revision_since_snapshot():
    before = {"eps": {"0y": {"avg": 14.64}, "+1y": {"avg": 15.85}}}
    after = {"eps": {"0y": {"avg": 14.20}, "+1y": {"avg": 15.85}}}
    r = revisions_since(before, after)
    assert r["0y"]["change_pct"] == -3.01 and r["+1y"]["change_pct"] == 0.0


def test_plan_check_reports_unset_and_drift():
    pos = {"rows": [{"symbol": "XYZ", "weight_pct": 25.0}, {"symbol": "VGS.AX", "weight_pct": 3.4}]}
    empty = bc.plan_check(None, pos)
    assert empty["set"] == {"targets_pct": False, "max_single_stock_pct": False,
                            "espp_policy": False, "marginal_tax_rate": False}
    r = bc.plan_check({"targets_pct": {"VGS.AX": 20.0}, "max_single_stock_pct": 15}, pos)
    assert r["drift"][0] == {"symbol": "VGS.AX", "target_pct": 20.0, "actual_pct": 3.4, "drift_pp": -16.6}
    assert r["untargeted"] == ["XYZ"]
    assert r["over_single_stock_cap"][0]["symbol"] == "XYZ"


def test_plan_check_explicit_no_cap_counts_as_set():
    r = bc.plan_check({"max_single_stock_pct": "none"}, {"rows": [{"symbol": "XYZ", "weight_pct": 40.0}]})
    assert r["set"]["max_single_stock_pct"] and "over_single_stock_cap" not in r


def test_lot_intents_hold_and_sell_after_transfer():
    lots = [{"id": "A", "quantity": 10, "acquired": "2026-06-01",
             "intent": {"action": "hold", "until": "2027-06-02", "why": "CGT discount"}},
            {"id": "B", "quantity": 5, "acquired": "2026-09-01",
             "intent": {"action": "sell_after_transfer", "why": "take the discount"}}]
    waiting = bc.lot_intents(lots, 10, date(2026, 12, 15))
    assert waiting[0]["status"] == "holding" and waiting[0]["days_left"] == 169
    assert waiting[1]["status"] == "waiting for the transfer to arrive"
    arrived = bc.lot_intents(lots, 15, date(2027, 6, 2), lambda l: {"capital_gain_aud": 1.0})
    assert arrived[0]["status"] == "hold period reached"
    assert arrived[1]["status"] == "due under your rule" and arrived[1]["if_sold_today"] == {"capital_gain_aud": 1.0}


def test_trigger_scope_excludes_held_lot_until_its_date():
    lots = [{"id": "A", "quantity": 10, "purchase_price": 100.0},
            {"id": "B", "quantity": 5, "purchase_price": 150.0}]
    trig = {"price": 200.0, "excludes_lots": {"A": "2027-06-02"}}
    before = bc.trigger_scope(trig, lots, 10, date(2026, 12, 15))
    assert before["in_scope_shares"] == 0 and before["excluded"][0]["lot"] == "A"
    assert before["in_scope_avg_cost"] == 150.0
    both = bc.trigger_scope(trig, lots, 15, date(2026, 12, 15))
    assert both["in_scope_shares"] == 5
    after = bc.trigger_scope(trig, lots, 15, date(2027, 6, 2))
    assert after["in_scope_shares"] == 15 and after["excluded"] == []
