#!/usr/bin/env python3
"""
macOS Notification

Posts a notification to the macOS Notification Center via osascript.
Text is passed as argv to AppleScript, so quotes and newlines need no escaping.

Usage:
    python3 scripts/notification_mac.py --title "Market Brief Ready" \
      --subtitle "ACN $231.40 +1.2% | nothing material" \
      --message "No action needed"

Exit codes: 0 sent, 1 osascript failed, 2 not macOS / osascript missing.
"""

import argparse
import json
import shutil
import subprocess
import sys

MAX_LEN = 100

SCRIPT = """on run argv
    display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)
end run"""


def clip(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= MAX_LEN else text[: MAX_LEN - 1] + "…"


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a macOS notification")
    parser.add_argument("--title", required=True)
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--message", required=True)
    args = parser.parse_args()

    osascript = shutil.which("osascript") or "/usr/bin/osascript"
    if sys.platform != "darwin" or not shutil.which(osascript):
        print(json.dumps({"sent": False, "error": "osascript not available (not macOS?)"}))
        return 2

    title, subtitle, message = clip(args.title), clip(args.subtitle), clip(args.message)
    result = subprocess.run(
        [osascript, "-e", SCRIPT, title, subtitle, message],
        capture_output=True,
        text=True,
    )
    ok = result.returncode == 0
    out = {"sent": ok, "title": title, "subtitle": subtitle, "message": message}
    if not ok:
        out["error"] = result.stderr.strip()
    print(json.dumps(out, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
