"""Economic calendar assembly — feed normalisation, central-bank dates."""
from datetime import date, datetime, timezone

import calendar_sources as cs

FEED = [
    {"title": "Employment Change", "country": "AUD", "date": "2026-12-16T19:30:00-05:00",
     "impact": "High", "forecast": "23.0K", "previous": "-43.5K"},
    {"title": "MI Inflation Expectations", "country": "AUD", "date": "2026-12-16T19:00:00-05:00",
     "impact": "Low", "forecast": "", "previous": "4.4%"},
    {"title": "Retail Sales m/m", "country": "USD", "date": "2026-12-16T08:30:00-05:00",
     "impact": "High", "forecast": "0.0%", "previous": "0.2%"},
    {"title": "Bank Holiday", "country": "AUD", "date": "2026-12-25T00:00:00-05:00",
     "impact": "Holiday", "forecast": "", "previous": ""},
]
NOW = datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc)  # Tue 15 Dec 13:00 AEDT
END = datetime(2026, 12, 22, 2, 0, tzinfo=timezone.utc)


def test_feed_filters_region_and_impact_and_converts_to_sydney_time():
    ev = cs.normalize_ff_events(FEED, "AU", "medium", NOW, END)
    assert [e["event"] for e in ev] == ["Employment Change"]
    # 19:30 New York (EST, UTC-5) = 11:30 Sydney (AEDT, UTC+11) next day
    assert ev[0]["time_local"].startswith("Thu 17 Dec 2026 11:30")


def test_holidays_kept_whatever_the_impact_floor():
    ev = cs.normalize_ff_events(FEED, "AU", "high", NOW, datetime(2026, 12, 31, tzinfo=timezone.utc))
    assert "Bank Holiday" in [e["event"] for e in ev]


def test_central_bank_decision_times():
    feb = cs.central_bank_events("AU", datetime(2027, 2, 1, tzinfo=timezone.utc),
                                 datetime(2027, 2, 28, tzinfo=timezone.utc))
    assert len(feb) == 1 and feb[0]["time_local"].startswith("Tue 09 Feb 2027 14:30")
    jan = cs.central_bank_events("US", datetime(2027, 1, 1, tzinfo=timezone.utc),
                                 datetime(2027, 1, 31, tzinfo=timezone.utc))
    # FOMC 2pm New York on 27 Jan = 6am Sydney on 28 Jan
    assert jan[0]["time_local"].startswith("Thu 28 Jan 2027 06:00")


def test_meeting_tables_are_sorted_and_cover_next_year():
    for cb in cs.CENTRAL_BANKS.values():
        assert cb["dates"] == sorted(cb["dates"])
    assert cs.coverage_warning(date(2026, 12, 15)) is None
    assert "refresh" in cs.coverage_warning(date(2028, 10, 1))


def test_build_calendar_adds_rate_decision_and_flags_short_feed(monkeypatch):
    def fake_fetch(which, **_):
        return {"events": FEED if which == "thisweek" else [], "status": "ok", "stale": False}
    monkeypatch.setattr(cs, "fetch_ff_week", fake_fetch)
    cal = cs.build_calendar("AU", days=60, min_impact="medium",
                            now=datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc))
    names = [e["event"] for e in cal["events"]]
    assert "Employment Change" in names and "RBA cash rate decision" in names
    assert cal["feed_covers_to"] == "2026-12-25"
    assert any("feed covers up to" in n for n in cal["notes"])
