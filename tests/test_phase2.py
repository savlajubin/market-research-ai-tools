"""Lot ledger CGT maths, analyst rating changes, earnings reactions, peers."""
from datetime import date

import pandas as pd
import pytest

import lots
from fundamental_analysis import FundamentalAnalyzer
from peers import compare

LOT_A = {"id": "A", "symbol": "XYZ", "quantity": 10, "currency": "USD", "acquired": "2026-05-01",
         "purchase_price": 85.0, "cgt_cost_per_share": 100.0, "fx_at_acquisition": 0.70}
LOT_B = {"id": "B", "symbol": "XYZ", "quantity": 5, "currency": "USD", "acquired": "2026-11-01",
         "purchase_price": 170.0, "cgt_cost_per_share": 200.0, "fx_at_acquisition": 0.70}


def test_discount_needs_twelve_months_excluding_both_days():
    assert lots.discount_eligible_from(date(2026, 5, 1)) == date(2027, 5, 2)
    assert lots.discount_eligible_from(date(2028, 2, 29)) == date(2029, 3, 1)


def test_gain_uses_acquisition_fx_for_cost_and_sale_fx_for_proceeds():
    o = lots.lot_outcome(LOT_A, sale_price=120.0, fx_sale=0.60, sale_date=date(2026, 12, 15))
    assert o["cost_base_aud"] == round(10 * 100 / 0.70, 2)      # 1428.57
    assert o["proceeds_aud"] == 2000.0                          # 10 * 120 / 0.60
    assert o["capital_gain_aud"] == round(2000 - 1000 / 0.70, 2)
    assert not o["discount_applies"] and o["taxable_gain_aud"] == o["capital_gain_aud"]
    assert o["broker_profit"] == 350.0                          # vs the discounted price paid


def test_discount_halves_gain_once_eligible_but_never_a_loss():
    gain = lots.lot_outcome(LOT_A, 120.0, 0.60, date(2027, 5, 2))
    assert gain["discount_applies"] and gain["taxable_gain_aud"] == round(gain["capital_gain_aud"] / 2, 2)
    loss = lots.lot_outcome(LOT_B, 120.0, 0.70, date(2027, 11, 2))
    assert loss["capital_gain_aud"] < 0 and loss["taxable_gain_aud"] == loss["capital_gain_aud"]


def test_sales_after_reform_date_are_flagged():
    assert "rules_note" in lots.lot_outcome(LOT_A, 120.0, 0.6, date(2027, 7, 1))
    assert "rules_note" not in lots.lot_outcome(LOT_A, 120.0, 0.6, date(2027, 6, 30))


def test_report_scenarios_and_transit_mismatch():
    r = lots.report("XYZ", [120.0], None, data={"lots": [LOT_A, LOT_B]},
                    spot={"price": 120.0, "as_of_date": "2026-12-14"}, fx={"rate": 0.60, "as_of": None},
                    held=10, today=date(2026, 12, 15))
    assert [s["sale_date"] for s in r["scenarios"]] == ["2026-12-15", "2027-05-02", "2027-11-02"]
    assert r["all_lots_discount_eligible_from"] == "2027-11-02"
    assert "in transit" in r["quantity_mismatch"]
    assert r["scenarios"][0]["totals"]["quantity"] == 15


def test_rating_changes_mix_and_recent_actions():
    recs = pd.DataFrame({"period": ["0m", "-1m", "-2m", "-3m"], "strongBuy": [2, 2, 2, 3],
                         "buy": [9, 9, 8, 9], "hold": [17, 17, 17, 15], "sell": [0] * 4, "strongSell": [0] * 4})
    acts = pd.DataFrame({
        "Firm": ["Morgan Stanley", "Wedbush", "Old Firm"],
        "ToGrade": ["Equal-Weight", "Outperform", "Buy"], "FromGrade": ["Equal-Weight", "", "Hold"],
        "Action": ["main", "init", "up"], "currentPriceTarget": [236.0, 266.0, 300.0],
        "priorPriceTarget": [195.0, 0.0, 250.0],
    }, index=pd.to_datetime(["2026-12-11", "2026-11-25", "2026-09-01"]))
    out = FundamentalAnalyzer.rating_changes(recs, acts, today=pd.Timestamp("2026-12-15"))
    assert out["rating_mix"]["now"]["buy_share_pct"] == 39.3
    assert out["rating_mix"]["three_months_ago"]["hold"] == 15
    ra = out["recent_actions"]
    assert ra["count"] == 2 and ra["initiations"] == 1 and ra["upgrades"] == 0
    assert ra["target_raises"] == 1 and ra["median_target_change_pct"] == 21.0


def test_earnings_reaction_before_open_and_after_close():
    idx = pd.to_datetime(["2026-12-16", "2026-12-17", "2026-12-18"]).tz_localize("America/New_York")
    closes = pd.Series([100.0, 90.0, 99.0], index=idx)
    pre = pd.Timestamp("2026-12-17 08:00", tz="America/New_York")
    post = pd.Timestamp("2026-12-17 16:05", tz="America/New_York")
    assert FundamentalAnalyzer.earnings_reaction(closes, pre) == -10.0
    assert FundamentalAnalyzer.earnings_reaction(closes, post) == 10.0


def test_peer_compare_ratio_vs_points():
    target = {"forward_pe": 15.0, "fcf_yield_pct": 7.0, "change_1y_pct": -10.0}
    peers = [{"forward_pe": 10.0, "fcf_yield_pct": 8.0, "change_1y_pct": -20.0},
             {"forward_pe": 14.0, "fcf_yield_pct": None, "change_1y_pct": -30.0}]
    c = compare(target, peers)
    assert c["forward_pe"]["peer_median"] == 12.0 and c["forward_pe"]["vs_median_pct"] == 25.0
    assert c["forward_pe"]["rank_high_to_low"] == 1 and c["forward_pe"]["of"] == 3
    assert c["fcf_yield_pct"]["vs_median_pp"] == -1.0 and c["fcf_yield_pct"]["of"] == 2
    assert c["change_1y_pct"]["vs_median_pp"] == 15.0


def test_analyst_action_cache_survives_a_patchy_response(tmp_path):
    full = pd.DataFrame({"Firm": ["Morgan Stanley", "Wedbush", "Baird"], "ToGrade": ["EW", "Outperform", "Buy"],
                         "FromGrade": ["EW", "", "Buy"], "Action": ["main", "init", "main"],
                         "currentPriceTarget": [236.0, 266.0, 250.0], "priorPriceTarget": [195.0, 0.0, 245.0]},
                        index=pd.DatetimeIndex(pd.to_datetime(["2026-12-11 14:41", "2026-11-25 16:01",
                                                               "2026-10-21 09:23"]), name="GradeDate"))
    FundamentalAnalyzer.merge_action_cache("T", full, tmp_path)
    merged = FundamentalAnalyzer.merge_action_cache("T", full.iloc[[2]], tmp_path)
    assert list(merged["Firm"]) == ["Morgan Stanley", "Wedbush", "Baird"]
    out = FundamentalAnalyzer.rating_changes(None, merged, today=pd.Timestamp("2026-12-15"))
    assert out["recent_actions"]["count"] == 2
