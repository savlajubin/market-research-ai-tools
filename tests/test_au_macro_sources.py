"""ABS and RBA parsing — offline, from captured CSV shapes."""
from datetime import datetime

from abs_data import ABSFetcher
from rba_data import RBAFetcher

ABS_CPI = """DATAFLOW,MEASURE,INDEX,TSEST,REGION,FREQ,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,OBS_STATUS,DECIMALS,OBS_COMMENT,BASE_PERIOD
ABS:CPI(2.0.0),3,10001,10,50,M,2026-08,4,PCT,,,,25
ABS:CPI(2.0.0),3,10001,10,50,M,2026-10,4.9,PCT,,,,25
ABS:CPI(2.0.0),3,10001,10,50,M,2026-09,4.3,PCT,,,,25
"""

ABS_GDP_LEVELS = """DATAFLOW,MEASURE,DATA_ITEM,TSEST,REGION,FREQ,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,UNIT_MULT,OBS_STATUS,OBS_COMMENT
ABS:ANA_AGG(1.0.0),M1,GPM,20,AUS,Q,2025-Q2,704418,AUD,6,,
ABS:ANA_AGG(1.0.0),M1,GPM,20,AUS,Q,2025-Q3,707362,AUD,6,,
ABS:ANA_AGG(1.0.0),M1,GPM,20,AUS,Q,2026-Q2,718443,AUD,6,,
ABS:ANA_AGG(1.0.0),M1,GPM,20,AUS,Q,2026-Q3,720867,AUD,6,,
"""

# Shape of RBA table A2 (decisions as announced). Early rows use ranges
# like "17.00 to 17.50", which must be skipped, not crash.
RBA_A2 = """﻿A2 RESERVE BANK OF AUSTRALIA – CHANGES IN MONETARY POLICY AND ADMINISTERED RATES
Title,Change in Cash Rate Target,New Cash Rate Target
Description,Change,The Cash Rate Target As Announced
Frequency,As announced,As announced
Type,Original,Original
Units,Per cent,Per cent


Source,RBA,RBA
Publication date,08-Dec-2026,08-Dec-2026
Series ID,ARBAMPCCCR,ARBAMPCNCRT
23-Jan-1990,-0.50 to -1.00,17.00 to 17.50
13-Aug-2025,-0.25,3.60
04-Feb-2026,+0.25,3.85
18-Mar-2026,+0.25,4.10
06-May-2026,+0.25,4.35
30-Sep-2026,+0.25,4.60
04-Nov-2026,+0.25,4.85
"""


def test_abs_cpi_parses_newest_first_regardless_of_row_order():
    obs = ABSFetcher()._parse_observations(ABS_CPI)
    assert [o["period"] for o in obs] == ["2026-10", "2026-09", "2026-08"]
    assert obs[0]["value"] == 4.9


def test_abs_cpi_headline_key_is_all_groups_not_bread():
    # 30002 is "Bread and cereal products"; 10001 is all groups.
    assert ABSFetcher.CPI_HEADLINE_KEY.split(".")[1] == "10001"


def test_abs_quarter_normalisation():
    assert ABSFetcher._normalize_period("2026-Q3") == "2026-09-01"
    assert ABSFetcher._normalize_period("2026-10") == "2026-10-01"


def test_gdp_yoy_from_levels_matches_same_quarter_last_year():
    obs = ABSFetcher()._parse_observations(ABS_GDP_LEVELS)
    yoy = ABSFetcher.yoy_from_levels(obs)
    assert yoy[0]["period"] == "2026-Q3"
    assert yoy[0]["value"] == round((720867 / 707362 - 1) * 100, 2)  # 1.91


def test_rba_a2_current_target_and_trend():
    f = RBAFetcher()
    targets = f._parse_table(RBA_A2, "ARBAMPCNCRT")
    changes = f._parse_table(RBA_A2, "ARBAMPCCCR")
    s = RBAFetcher._decision_summary(targets, changes, today=datetime(2026, 12, 15))
    assert s["value"] == 4.85
    assert s["effective_since"] == "2026-11-04"
    assert s["trend"] == "rising"
    assert s["moves_last_12m"] == 5          # Aug-2025 cut is > 12 months back
    assert s["net_change_12m_pp"] == 1.25


def test_rba_trend_stable_when_no_moves_in_a_year():
    f = RBAFetcher()
    targets = f._parse_table(RBA_A2, "ARBAMPCNCRT")
    changes = f._parse_table(RBA_A2, "ARBAMPCCCR")
    s = RBAFetcher._decision_summary(targets, changes, today=datetime(2028, 6, 1))
    assert s["trend"] == "stable" and s["moves_last_12m"] == 0
