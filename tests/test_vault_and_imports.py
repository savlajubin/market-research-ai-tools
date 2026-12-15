"""Brief state parsing and the Betashares activity replay."""
from pathlib import Path

import betashares_import as bi
from prior_brief import parse_state

BRIEF = """# Daily Market Brief

text

<!-- BRIEF-STATE
date: 2026-12-14
acn_spot: 238.93
hold_test: 3/4
ibkr_in_sync: true
-->
"""

ACTIVITY = """Effective Date,Activity Type,Gross,Symbol,Brokerage,Price,Quantity,Details
16/07/2026,Distribution reinvestment,52.05,VGS,0,150.00,0.347,DRP
16/07/2026,Distribution,52.05,VGS,0,,,Distribution
02/05/2026,Buy,1500.00,VGS,0,150.00,10,Buy VGS
01/05/2026,Deposit,2000.00,,,,,Deposit
"""


def test_parse_state_reads_scalars():
    s = parse_state(BRIEF)
    assert s["acn_spot"] == 238.93 and s["hold_test"] == "3/4" and s["ibkr_in_sync"] is True


def test_betashares_replay_handles_drp_and_newest_first_export(tmp_path: Path):
    csv_file = tmp_path / "activity.csv"
    csv_file.write_text(ACTIVITY, encoding="utf-8")
    warnings = []
    rows, cols = bi.load_rows(csv_file, warnings)
    assert [r["kind"] for r in rows] == ["deposit", "buy", "distribution", "drp"]
    book = bi.replay(rows, warnings)
    assert book["positions"]["VGS.AX"]["quantity"] == 10.347
    assert book["cash"] == 500.0                     # DRP cash in and out nets to zero
    assert book["history_looks_complete"] and not warnings
