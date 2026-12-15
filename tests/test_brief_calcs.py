"""Brief calculations: exit zone, hysteresis, hold test, exposure, continuity."""
from datetime import date

import brief_calcs as bc

# Daily / weekly tested levels as technical_analysis.py returned them on 2026-12-14.
DAILY = {"indicators": {"sma_50": 236.75, "sma_200": 189.09, "rsi_14": 59.9, "macd": {"histogram": -0.23}},
         "levels": {"clear_air_above": False, "tested_resistance": [
             {"price": 247.67, "touches": 2, "last_touch": "2025-10-29"},
             {"price": 253.11, "touches": 3, "last_touch": "2026-01-02"},
             {"price": 264.67, "touches": 5, "last_touch": "2026-12-04"},
             {"price": 282.86, "touches": 3, "last_touch": "2026-01-14"}]}}
WEEKLY = {"indicators": {"sma_50": 199.35, "sma_200": 272.8, "macd": {"histogram": 4.54}},
          "levels": {"tested_resistance": [{"price": 245.95, "touches": 4, "last_touch": "2023-05-08"},
                                           {"price": 249.53, "touches": 2, "last_touch": "2025-12-29"},
                                           {"price": 265.41, "touches": 4, "last_touch": "2025-06-16"}]}}


def cand(spot=238.93, mean=246.56, high=300.0, val=279.54):
    return bc.exit_zone_candidate(spot, DAILY, WEEKLY, mean, high, val)


def test_zone_matches_the_2026_12_14_brief():
    c = cand()
    assert (c["low"], c["high"]) == (246.56, 253.11)
    assert c["low_basis"] == "analyst mean" and "3 touches" in c["high_basis"]
    assert [w["price"] for w in c["weekly_confirms"]] == [245.95, 249.53]
    assert c["corroboration"] == "conservative" and not c["unclear"]
    assert (c["span_low"], c["span_high"]) == (246.56, 300.0)


def test_zone_when_spot_is_above_the_mean_starts_at_next_tested_level():
    c = cand(spot=250.0, mean=244.92)
    assert c["low"] == 253.11 and c["high"] == 264.67


def test_valuation_never_sets_a_bound_and_low_ceiling_marks_it_unclear():
    c = cand(val=230.0)
    assert (c["low"], c["high"]) == (246.56, 253.11)
    assert c["unclear"] and c["corroboration"] == "stretched"


def test_hysteresis_first_run_and_quiet_day():
    c = cand()
    assert bc.apply_hysteresis(c, 238.93, None)["status"] == "new"
    prior = {"acn_spot": 240.05, "acn_exit_zone_low": 246.56, "acn_exit_zone_high": 253.11,
             "acn_analyst_mean": 246.56, "acn_analyst_high": 300.0}
    z = bc.apply_hysteresis(c, 238.93, prior)
    assert z["status"] == "unchanged" and z["triggers"] == []


def test_hysteresis_moves_and_names_trigger_when_mean_changes():
    prior = {"acn_spot": 240.05, "acn_exit_zone_low": 244.92, "acn_exit_zone_high": 253.11,
             "acn_analyst_mean": 244.92}
    z = bc.apply_hysteresis(cand(), 238.93, prior)
    assert z["status"] == "moved" and z["low"] == 246.56
    assert any("analyst mean changed" in t for t in z["triggers"])


def test_hysteresis_holds_prior_zone_when_no_trigger_fired():
    prior = {"acn_spot": 238.0, "acn_exit_zone_low": 258.53, "acn_exit_zone_high": 265.16,
             "acn_analyst_mean": 246.56}
    z = bc.apply_hysteresis(cand(), 238.93, prior)
    assert (z["low"], z["high"]) == (258.53, 265.16) and z["status"] == "unchanged"
    assert z["candidate"] == [246.56, 253.11] and "no trigger fired" in z["note"]


def test_hysteresis_price_crossing_a_bound_fires():
    prior = {"acn_spot": 240.0, "acn_exit_zone_low": 246.56, "acn_exit_zone_high": 253.11,
             "acn_analyst_mean": 246.56}
    z = bc.apply_hysteresis(cand(spot=250.0, mean=246.56), 250.0, prior)
    assert any("crossed the prior lower bound" in t for t in z["triggers"])


def test_new_tested_level_inside_zone_fires_only_when_new():
    prior = {"acn_spot": 238.0, "acn_exit_zone_low": 246.56, "acn_exit_zone_high": 253.11,
             "acn_analyst_mean": 246.56, "acn_tested_levels": "253.11,264.67"}
    z = bc.apply_hysteresis(cand(), 238.93, prior)
    assert any("new tested level $247.67" in t for t in z["triggers"])
    prior["acn_tested_levels"] = "247.67,253.11,264.67,282.86"
    assert bc.apply_hysteresis(cand(), 238.93, prior)["triggers"] == []


def test_hold_test_majority_rule():
    h = bc.hold_test(238.93, "2026-12-17", "2027-05-31", 246.56, DAILY, WEEKLY, "AVOID")
    assert h["count"] == 3 and h["met"]
    assert h["state_items"] == "catalyst=yes,below_mean=yes,trend=yes,recommend=no"
    h2 = bc.hold_test(250.0, "2027-07-01", "2027-05-31", 246.56, DAILY, WEEKLY, "AVOID")
    assert h2["count"] == 1 and not h2["met"]


def test_profit_at_price_uses_broker_cost():
    m = bc.at_price(220.0, 238.93, 40, 150.0, 1 / 0.65)
    assert m["profit_usd"] == 2800.0 and m["distance_usd"] == -18.93 and m["reached"]


STATE = {"accounts": {
    "betashares": {"currency": "AUD", "cash": 0.06, "positions": [
        {"symbol": "VGS.AX", "quantity": 10, "last_updated": "2026-12-04T10:00:00"},
        {"symbol": "XXX.AX", "quantity": 1000, "last_updated": "2026-09-01T10:00:00"}]},
    "interactive_brokers": {"currency": "USD", "cash": 500.0, "positions": [
        {"symbol": "ACN", "quantity": 40, "avg_cost_per_share": 150.0},
        {"symbol": "NOK", "quantity": 4, "avg_cost_per_share": 14.0}]}}}
QUOTES = {"VGS.AX": {"price": 160.0, "change_pct": 0.5}, "XXX.AX": {"price": 0.5, "change_pct": 4.0},
          "ACN": {"price": 240.0, "change_pct": -3.5}, "NOK": {"price": 7.5, "change_pct": 4.0}}


def test_positions_weights_flags_and_sleeves():
    p = bc.value_positions(STATE, QUOTES, {"AUD": 1.0, "USD": 1.5}, 1.0, 3.0, 5.0)
    acn = next(r for r in p["rows"] if r["symbol"] == "ACN")
    nok = next(r for r in p["rows"] if r["symbol"] == "NOK")
    xxx = next(r for r in p["rows"] if r["symbol"] == "XXX.AX")
    assert acn["value_aud"] == 14400.0 and acn["mover"]
    assert nok["de_minimis"] and not nok["mover"]          # 4% < the 5% de minimis threshold
    assert xxx["sub_dollar"] and xxx["mover"]
    assert p["top"]["symbol"] == "ACN"
    assert p["sleeves"]["stake"]["in_state_file"] is False
    assert p["cash_materially_above_zero"][0]["sleeve"] == "interactive_brokers"
    assert round(sum(r["weight_pct"] for r in p["rows"]), 1) == 100.0


def test_betashares_staleness_flags_distribution_and_age():
    s = bc.betashares_staleness(STATE, date(2026, 12, 15), 90)
    assert s["oldest_update"] == "2026-09-01" and s["age_days"] == 105
    assert s["distributions_since"] == ["2026-10-20"] and s["nudge"]
    fresh = {"accounts": {"betashares": {"positions": [{"last_updated": "2026-12-04"}]}}}
    assert not bc.betashares_staleness(fresh, date(2026, 12, 15), 90)["nudge"]
    assert bc.betashares_staleness(fresh, date(2027, 1, 21), 90)["nudge"]


def test_earnings_context_reach_flags():
    fund = {"earnings": {"next": {"date_us": "2026-12-17"}, "reaction": {"median_abs_move_pct": 7.0}}}
    e = bc.earnings_context(fund, 233.94, 220.0, 246.56)
    assert e["typical_move"]["reaches_trigger"] and e["typical_move"]["reaches_zone"]
    e2 = bc.earnings_context(fund, 260.0, 220.0, 246.56)
    assert not e2["typical_move"]["reaches_trigger"] and not e2["typical_move"]["reaches_zone"]


def test_continuity_persistence_and_crossed_levels():
    history = [{"date": "2026-12-14", "state": {"acn_spot": 238.93, "acn_analyst_mean": 246.56, "hold_test": "3/4",
                                                "acn_exit_zone_low": 246.56, "acn_exit_zone_high": 253.11,
                                                "top_weight_pct": 30.0}},
               {"date": "2026-12-11", "state": {"acn_spot": 240.05, "acn_analyst_mean": 244.92, "hold_test": "3/4",
                                                "acn_exit_zone_low": 244.92, "acn_exit_zone_high": 253.11}},
               {"date": "2026-12-09", "state": {"acn_spot": 251.95, "acn_analyst_mean": 243.76, "hold_test": "2/4"}}]
    c = bc.continuity(history, {"acn_spot": 248.0, "trigger": 220.0, "analyst_mean": 246.56,
                                "hold_test_count": 3, "top_weight_pct": 31.0}, date(2026, 12, 15))
    assert c["say_since"] == "yesterday"
    assert c["above_trigger"]["prior_runs_same"] == 3
    assert c["below_mean"] == {"now": False, "prior_runs_same": 0}
    assert c["hold_test"]["prior_runs_same"] == 2
    assert c["levels_crossed_since_prior"][0]["level"] == 246.56
    assert bc.continuity([], {}, date(2026, 12, 15)) == {"cold_start": True}


def test_state_block_skips_missing_and_formats_bools():
    block = bc.state_block({"date": "2026-12-15", "x": None, "ok": True, "n": 3})
    assert block == "<!-- BRIEF-STATE\ndate: 2026-12-15\nok: true\nn: 3\n-->"
