#!/usr/bin/env python3
"""
Prior Brief Reader

Returns the most recent genuine daily market brief(s) from the research
vault, dated before today, with their parsed BRIEF-STATE scalar blocks.
Read-only unless --archive --apply is given.

Usage:
    # Most recent brief before today (prose + state)
    python3 scripts/prior_brief.py --n 1

    # Last 3 briefs, state blocks only (cheap history scan)
    python3 scripts/prior_brief.py --n 3 --state-only

    # Vault compaction: dry run, then apply
    python3 scripts/prior_brief.py --archive --older-than 180
    python3 scripts/prior_brief.py --archive --older-than 180 --apply

Rules:
    - Only entries with category "market_brief" whose file is named
      daily-market-brief* count. Other research is ignored.
    - Same-day duplicates collapse to the latest file.
    - No date arithmetic: the most recent brief that exists is returned.
    - --archive writes each brief's state to research/brief_history.jsonl
      before deleting, and refuses to delete a brief whose state it cannot
      recover.
"""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import ROOT, RESEARCH_DIR, project_path  # noqa: E402

INDEX_FILE = RESEARCH_DIR / "index.json"
HISTORY_FILE = RESEARCH_DIR / "brief_history.jsonl"
STATE_RE = re.compile(r"<!--\s*BRIEF-STATE\s*\n(.*?)-->", re.DOTALL)
NAME_PREFIX = "daily-market-brief"


def parse_scalar(value: str):
    v = value.strip()
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v) if any(c in v for c in ".eE") else int(v)
    except ValueError:
        return v


def parse_state(text: str) -> Dict:
    matches = STATE_RE.findall(text)
    if not matches:
        return {}
    state = {}
    for line in matches[-1].splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        if key:
            state[key] = parse_scalar(val)
    return state


def strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :].lstrip("\n")
    return text


def load_entries(warnings: List[str]) -> List[Dict]:
    """All brief entries, from the index plus any brief files it misses."""
    entries: Dict[str, Dict] = {}
    if INDEX_FILE.exists():
        try:
            index = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
            for e in index.get("entries", []):
                fp = e.get("filepath", "")
                if e.get("category") != "market_brief":
                    continue
                if not Path(fp).name.startswith(NAME_PREFIX):
                    continue
                entries[fp] = e
        except (json.JSONDecodeError, OSError) as exc:
            warnings.append(f"index.json unreadable ({exc}); scanning files only")
    else:
        warnings.append("research/index.json not found; scanning files only")

    for path in RESEARCH_DIR.glob(f"*/{NAME_PREFIX}*.md"):
        fp = str(path.relative_to(ROOT))  # same form as index.json entries
        if fp not in entries:
            entries[fp] = {"filepath": fp, "date": path.parent.name, "title": path.stem}

    out = []
    for fp, e in entries.items():
        path = project_path(fp)
        if not path.exists():
            warnings.append(f"indexed brief missing on disk: {fp}")
            continue
        d = str(e.get("date") or path.parent.name)[:10]
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            warnings.append(f"bad date '{d}' for {fp}; skipped")
            continue
        out.append({"date": d, "filepath": fp, "title": e.get("title", path.stem),
                    "mtime": path.stat().st_mtime})
    return out


def collapse_same_day(entries: List[Dict]) -> List[Dict]:
    latest: Dict[str, Dict] = {}
    for e in entries:
        cur = latest.get(e["date"])
        if cur is None or e["mtime"] > cur["mtime"]:
            latest[e["date"]] = e
    return sorted(latest.values(), key=lambda e: e["date"], reverse=True)


def read_briefs(n: int, state_only: bool) -> Dict:
    warnings: List[str] = []
    today = date.today()
    briefs = [e for e in collapse_same_day(load_entries(warnings)) if e["date"] < today.isoformat()]

    results = []
    for e in briefs[:n]:
        text = project_path(e["filepath"]).read_text(encoding="utf-8")
        state = parse_state(text)
        if not state:
            warnings.append(f"{e['date']}: no BRIEF-STATE block; read prose from filepath")
        item = {
            "date": e["date"],
            "age_days": (today - datetime.strptime(e["date"], "%Y-%m-%d").date()).days,
            "filepath": e["filepath"],
            "title": e["title"],
            "state": state,
        }
        if not state_only:
            item["content"] = STATE_RE.sub("", strip_frontmatter(text)).rstrip()
        results.append(item)

    out = {"found": len(results), "today": today.isoformat(), "briefs": results, "warnings": warnings}
    if results:
        out["age_days"] = results[0]["age_days"]
        out["filepath"] = results[0]["filepath"]
        out["state"] = results[0]["state"]
    return out


def archive(older_than: int, apply: bool) -> Dict:
    warnings: List[str] = []
    today = date.today()
    entries = load_entries(warnings)  # every file, duplicates included
    old = [e for e in entries
           if (today - datetime.strptime(e["date"], "%Y-%m-%d").date()).days > older_than]

    planned, refused = [], []
    for e in sorted(old, key=lambda x: x["date"]):
        state = parse_state(project_path(e["filepath"]).read_text(encoding="utf-8"))
        (planned if state else refused).append({**e, "state": state})

    out = {
        "dry_run": not apply,
        "older_than_days": older_than,
        "to_archive": [p["filepath"] for p in planned],
        "refused_no_state": [r["filepath"] for r in refused],
        "warnings": warnings,
    }
    if not apply or not planned:
        return out

    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        for p in planned:
            f.write(json.dumps({"date": p["date"], "title": p["title"],
                                "filepath": p["filepath"], "state": p["state"]}) + "\n")

    removed = {p["filepath"] for p in planned}
    for fp in removed:
        project_path(fp).unlink()
        try:
            project_path(fp).parent.rmdir()  # only succeeds if the day folder is now empty
        except OSError:
            pass

    if INDEX_FILE.exists():
        index = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        index["entries"] = [e for e in index.get("entries", []) if e.get("filepath") not in removed]
        index["last_updated"] = datetime.now().isoformat()
        INDEX_FILE.write_text(json.dumps(index, indent=2), encoding="utf-8")

    out["archived_to"] = str(HISTORY_FILE)
    out["removed"] = len(removed)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Read prior daily market briefs")
    parser.add_argument("--n", type=int, default=1, help="How many prior briefs to return")
    parser.add_argument("--state-only", action="store_true", help="Return only BRIEF-STATE blocks")
    parser.add_argument("--archive", action="store_true", help="Compact old briefs into brief_history.jsonl")
    parser.add_argument("--older-than", type=int, default=180, help="Archive briefs older than N days")
    parser.add_argument("--apply", action="store_true", help="Actually delete when archiving")
    args = parser.parse_args()

    if not RESEARCH_DIR.exists():
        print(json.dumps({"found": 0, "briefs": [], "warnings": ["research/ not found; run from toolkit root"]}))
        return 0

    if args.archive:
        print(json.dumps(archive(args.older_than, args.apply), indent=2))
    else:
        print(json.dumps(read_briefs(max(1, args.n), args.state_only), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
