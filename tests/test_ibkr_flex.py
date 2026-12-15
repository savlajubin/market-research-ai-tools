"""IBKR Flex parsing, reconciliation and the --apply safety guard."""
from ibkr_flex import apply_guard, parse_statement, reconcile, redact

XML = """<FlexQueryResponse queryName="q" type="AF"><FlexStatements count="1">
<FlexStatement accountId="example" fromDate="20260105" toDate="20260105" whenGenerated="20260106;101500">
<OpenPositions>
 <OpenPosition symbol="ACN" position="30" costBasisMoney="6000.00" markPrice="250.00" currency="USD" levelOfDetail="SUMMARY"/>
 <OpenPosition symbol="NVDA" position="0.5" costBasisMoney="60.00" markPrice="130.0" currency="USD" levelOfDetail="SUMMARY"/>
 <OpenPosition symbol="ACN" position="10" costBasisMoney="2200.00" markPrice="250.00" currency="USD" levelOfDetail="LOT"/>
</OpenPositions>
<CashReport>
 <CashReportCurrency currency="BASE_SUMMARY" endingCash="5.00"/>
 <CashReportCurrency currency="USD" endingCash="0"/>
 <CashReportCurrency currency="AUD" endingCash="5.00"/>
</CashReport>
<EquitySummaryInBase><EquitySummaryByReportDateInBase reportDate="20260105" total="10000.00"/></EquitySummaryInBase>
</FlexStatement></FlexStatements></FlexQueryResponse>"""

EMPTY = XML.split("<OpenPositions>")[0] + "<OpenPositions/>" + XML.split("</OpenPositions>")[1]

STATE = {"currency": "USD", "cash": 0.0, "positions": [
    {"symbol": "ACN", "quantity": 20.0, "total_cost": 4000.00},
    {"symbol": "NVDA", "quantity": 0.5, "total_cost": 60.00},
]}


def test_parse_keeps_summary_rows_only():
    stmt = parse_statement(XML)
    assert stmt["positions"]["ACN"]["quantity"] == 30          # LOT row not double-counted
    assert stmt["positions"]["ACN"]["avg_cost_per_share"] == 200.0
    assert stmt["cash"] == {"USD": 0.0, "AUD": 5.0}
    assert stmt["nav_total_base"] == 10000.0


def test_reconcile_reports_quantity_and_cost_drift():
    r = reconcile(parse_statement(XML), STATE)
    assert not r["in_sync"]
    acn = r["drifts"][0]
    assert acn["symbol"] == "ACN" and acn["quantity"] == {"state": 20.0, "ibkr": 30.0}


def test_guard_blocks_empty_statement_from_wiping_positions():
    stmt = parse_statement(EMPTY)
    r = reconcile(stmt, STATE)
    assert "refusing to wipe" in apply_guard(stmt, r, allow_removals=True)


def test_guard_requires_explicit_permission_to_remove_a_position():
    stmt = parse_statement(XML)
    state = {**STATE, "positions": STATE["positions"] + [{"symbol": "GLW", "quantity": 0.25, "total_cost": 30}]}
    r = reconcile(stmt, state)
    assert "GLW" in apply_guard(stmt, r, allow_removals=False)
    assert apply_guard(stmt, r, allow_removals=True) is None


def test_guard_allows_ordinary_drift():
    stmt = parse_statement(XML)
    assert apply_guard(stmt, reconcile(stmt, STATE), allow_removals=False) is None


def test_token_redacted_from_errors():
    out = redact("Max retries exceeded with url: /SendRequest?t=1234567890&q=555&v=3")
    assert "1234567890" not in out and "555" not in out
