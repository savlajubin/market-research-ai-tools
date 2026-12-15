"""Alpha Vantage / FRED helpers and secret redaction."""
from economic_calendar import EconomicData, redact


def test_latest_value_skips_bond_holiday_dots():
    data = {"data": [{"date": "2026-11-26", "value": "."}, {"date": "2026-11-25", "value": "4.41"}]}
    latest = EconomicData._latest_value(None, data)
    assert latest == {"date": "2026-11-25", "value": "4.41"}


def test_latest_value_none_when_all_missing():
    assert EconomicData._latest_value(None, {"data": [{"date": "x", "value": "."}]}) is None


def test_us_gdp_yoy_from_quarterly_levels():
    data = {"data": [
        {"date": "2026-07-01", "value": "6202.4"},
        {"date": "2026-04-01", "value": "6180.0"},
        {"date": "2025-07-01", "value": "6080.0"},
        {"date": "2025-04-01", "value": "."},
    ]}
    yoy = EconomicData._yoy_from_quarterly(data)
    assert yoy == [{"date": "2026-07-01", "value": round((6202.4 / 6080.0 - 1) * 100, 2)}]


def test_redact_hides_every_key_style():
    msg = ("GET /query?function=CPI&apikey=AV123&x=1 /calendar?token=FH456 "
           "/fred?api_key=FR789 /v2/everything?q=ACN&apiKey=NA000 /SendRequest?t=IB111&q=9")
    out = redact(msg)
    for secret in ("AV123", "FH456", "FR789", "NA000", "IB111"):
        assert secret not in out
    assert "function=CPI" in out
