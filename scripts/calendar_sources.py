#!/usr/bin/env python3
"""
Calendar sources for the economic calendar.

Finnhub's /calendar/economic returns 403 on the free tier, so the toolkit
builds its forward calendar from two free sources instead:

  1. The ForexFactory weekly JSON feed (nfs.faireconomy.media). No key.
     Carries every scheduled release with impact, forecast and previous.
     Limits: it covers the current week only; next week's file is
     published late in the week and 404s before then. Times carry a UTC
     offset (US Eastern) and are converted to Sydney time here.

  2. Central-bank meeting dates (RBA Monetary Policy Board, FOMC), held
     in a table below so dates beyond this week are always known. Each
     table records where and when it was checked; `coverage_warning()`
     flags when the tables run out.

Pure functions (`normalize_ff_events`, `central_bank_events`) take data in
and return data out, so they can be tested without the network.
"""

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

import requests

CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
FF_TTL_HOURS = 6
FF_URLS = {
    "thisweek": "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "nextweek": "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
}
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; investment-toolkit)"}

LOCAL_TZ = "Australia/Sydney"

# ForexFactory labels events by currency; map to the toolkit's regions.
FF_CURRENCY_TO_REGION = {"USD": "US", "AUD": "AU", "INR": "IN"}
IMPACT_RANK = {"low": 0, "medium": 1, "high": 2, "holiday": -1}

# ── Central-bank meetings ────────────────────────────────────────
# Decision is announced on the last day of each meeting:
#   RBA: 2:30pm Sydney time.  FOMC: 2:00pm New York time.
# Verified 2026-12-15 against:
#   https://www.rba.gov.au/schedules-events/board-meeting-schedules.html
#   https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
# (FOMC 2027 dates are "tentative until confirmed at the preceding meeting".)
RBA_DECISION_DATES = [
    # 2026
    "2026-02-03", "2026-03-17", "2026-05-05", "2026-06-16",
    "2026-08-11", "2026-09-29", "2026-11-03", "2026-12-08",
    # 2027
    "2027-02-09", "2027-03-23", "2027-05-04", "2027-06-22",
    "2027-08-10", "2027-09-28", "2027-11-02", "2027-12-14",
    # 2028
    "2028-02-08", "2028-03-28", "2028-05-02", "2028-06-20",
    "2028-08-01", "2028-09-19", "2028-11-07", "2028-12-12",
]
FOMC_DECISION_DATES = [
    # 2026
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
    # 2027
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
    "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17",
    # 2028 (only the first meeting is published so far)
    "2028-01-26",
]
CENTRAL_BANKS = {
    "AU": {"name": "RBA cash rate decision", "dates": RBA_DECISION_DATES,
           "time": "14:30", "tz": "Australia/Sydney"},
    "US": {"name": "FOMC rate decision", "dates": FOMC_DECISION_DATES,
           "time": "14:00", "tz": "America/New_York"},
}


def _tz(name: str):
    if ZoneInfo is None:
        return timezone.utc
    return ZoneInfo(name)


def _fmt_local(dt: datetime, tz_name: str = LOCAL_TZ) -> str:
    local = dt.astimezone(_tz(tz_name))
    return local.strftime("%a %d %b %Y %H:%M %Z")


# ── ForexFactory feed ────────────────────────────────────────────

def fetch_ff_week(which: str = "thisweek", cache_dir: Path = CACHE_DIR,
                  ttl_hours: float = FF_TTL_HOURS) -> Dict:
    """Fetch one week of the ForexFactory feed.

    Returns {"events": [...raw...], "status": str, "stale": bool}.
    A fresh cache is used; on fetch failure any cache is served with
    stale=True; with no cache the status explains the failure."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"ff_calendar_{which}.json"
    if cache.exists():
        age_h = (datetime.now().timestamp() - cache.stat().st_mtime) / 3600
        if age_h < ttl_hours:
            try:
                return {"events": json.loads(cache.read_text()), "status": "ok", "stale": False}
            except (OSError, ValueError):
                pass
    try:
        r = requests.get(FF_URLS[which], headers=_HEADERS, timeout=20)
        if r.status_code == 404 and which == "nextweek":
            return {"events": [], "status": "not yet published", "stale": False}
        r.raise_for_status()
        events = r.json()
        if not isinstance(events, list):
            raise ValueError("unexpected feed shape")
        try:
            cache.write_text(json.dumps(events))
        except OSError:
            pass
        return {"events": events, "status": "ok", "stale": False}
    except Exception as e:
        if cache.exists():
            try:
                return {"events": json.loads(cache.read_text()),
                        "status": f"ok (stale cache; refresh failed: {e})", "stale": True}
            except (OSError, ValueError):
                pass
        return {"events": [], "status": f"unavailable: {e}", "stale": False}


def normalize_ff_events(raw: List[Dict], region: str, min_impact: str,
                        start: datetime, end: datetime,
                        local_tz: str = LOCAL_TZ) -> List[Dict]:
    """Filter raw feed rows to one region, an impact floor and a time
    window; convert times to the local zone. `start`/`end` must be
    timezone-aware. Bank holidays are kept regardless of impact."""
    floor = IMPACT_RANK.get(min_impact.lower(), 0)
    out = []
    for e in raw:
        if FF_CURRENCY_TO_REGION.get(str(e.get("country", "")).upper()) != region:
            continue
        impact = str(e.get("impact", "low")).lower()
        rank = IMPACT_RANK.get(impact, 0)
        if impact != "holiday" and rank < floor:
            continue
        try:
            when = datetime.fromisoformat(e["date"])
        except (KeyError, TypeError, ValueError):
            continue
        if when.tzinfo is None:
            continue
        if not (start <= when <= end):
            continue
        out.append({
            "country": region,
            "event": e.get("title", ""),
            "impact": impact,
            "time_utc": when.astimezone(timezone.utc).isoformat(),
            "time_local": _fmt_local(when, local_tz),
            "forecast": e.get("forecast") or None,
            "previous": e.get("previous") or None,
            "source": "ForexFactory weekly feed",
        })
    out.sort(key=lambda x: x["time_utc"])
    return out


# ── Central-bank meetings ────────────────────────────────────────

def central_bank_events(region: str, start: datetime, end: datetime,
                        local_tz: str = LOCAL_TZ) -> List[Dict]:
    """Rate decisions for `region` whose announcement falls in the window."""
    cb = CENTRAL_BANKS.get(region)
    if not cb:
        return []
    out = []
    hh, mm = (int(x) for x in cb["time"].split(":"))
    for d in cb["dates"]:
        y, mo, da = (int(x) for x in d.split("-"))
        when = datetime(y, mo, da, hh, mm, tzinfo=_tz(cb["tz"]))
        if start <= when <= end:
            out.append({
                "country": region,
                "event": cb["name"],
                "impact": "high",
                "time_utc": when.astimezone(timezone.utc).isoformat(),
                "time_local": _fmt_local(when, local_tz),
                "forecast": None,
                "previous": None,
                "source": "central-bank schedule (hardcoded, verified 2026-12-15)",
            })
    return out


def next_central_bank_decision(region: str, after: datetime) -> Optional[Dict]:
    """The first scheduled decision after `after`, however far away."""
    far = after + timedelta(days=800)
    events = central_bank_events(region, after, far)
    return events[0] if events else None


def coverage_warning(today: Optional[date] = None) -> Optional[str]:
    """Warn when a central-bank table is about to run out (within ~4
    months of its last date), so the tables get refreshed in time."""
    today = today or date.today()
    msgs = []
    for region, cb in CENTRAL_BANKS.items():
        last = date.fromisoformat(cb["dates"][-1])
        if (last - today).days < 120:
            msgs.append(f"{cb['name']} dates end {last.isoformat()} — refresh the table in calendar_sources.py")
    return "; ".join(msgs) or None


# ── Combined ─────────────────────────────────────────────────────

def build_calendar(region: str, days: int = 7, min_impact: str = "medium",
                   now: Optional[datetime] = None) -> Dict:
    """Forward calendar for one region: feed releases (this week, and next
    week if published) plus central-bank decisions in the window."""
    now = now or datetime.now(timezone.utc)
    end = now + timedelta(days=days)

    feeds = {w: fetch_ff_week(w) for w in ("thisweek", "nextweek")}
    raw = feeds["thisweek"]["events"] + feeds["nextweek"]["events"]
    events = normalize_ff_events(raw, region, min_impact, now, end)

    # Central-bank decisions from the schedule. Skip one already present
    # from the feed (same day) to avoid listing it twice.
    rate_words = ("cash rate", "funds rate", "fomc", "rate statement", "policy rate")
    feed_rate_days = {e["time_utc"][:10] for e in events
                      if any(w in e["event"].lower() for w in rate_words)}
    for cb in central_bank_events(region, now, end):
        if cb["time_utc"][:10] not in feed_rate_days:
            events.append(cb)
    events.sort(key=lambda x: x["time_utc"])

    # How far the feed actually reaches: this week's file ends on the
    # coming Saturday (US time); next week's extends it when published.
    covered_to = None
    for w in ("nextweek", "thisweek"):
        dates = [r.get("date") for r in feeds[w]["events"] if r.get("date")]
        if dates:
            covered_to = max(dates)[:10]
            break

    status = feeds["thisweek"]["status"]
    notes = []
    if covered_to and covered_to < end.date().isoformat():
        notes.append(
            f"Release feed covers up to {covered_to}; after that only "
            "central-bank decisions are listed (next week's feed not yet published)."
        )
    warn = coverage_warning(now.date())
    if warn:
        notes.append(warn)

    return {
        "region": region,
        "days_ahead": days,
        "min_impact": min_impact,
        "window_local": f"{_fmt_local(now)} → {_fmt_local(end)}",
        "count": len(events),
        "events": events,
        "status": status,
        "feed_covers_to": covered_to,
        "next_central_bank_decision": next_central_bank_decision(region, now),
        "notes": notes,
        "sources": ["ForexFactory weekly feed (nfs.faireconomy.media)",
                    "RBA / Federal Reserve published meeting schedules"],
    }


if __name__ == "__main__":
    region = sys.argv[1] if len(sys.argv) > 1 else "AU"
    print(json.dumps(build_calendar(region.upper()), indent=2))
