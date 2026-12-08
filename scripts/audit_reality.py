#!/usr/bin/env python3
"""Rank entries that still need the review pass ("what it is actually like").

Two jobs:

  python3 scripts/audit_reality.py            # human summary + counts by state
  python3 scripts/audit_reality.py --queue    # write data/reality/queue.json for the worker

An entry is *unreviewed* when it has no `sources` and no `watch`. It is *urgent* when it is
also one of the places people will actually go: high rating, or a rental / deposit / flight /
overnight / boat in the offer. Those are the ones where a missing warning costs somebody a
day and a few hundred dollars, so they go to the front of the queue.

Exit code is 0 always: this is a report, not a gate. `scripts/gaps.py` is the gate for
coverage; this is the gate for honesty, and it is advisory.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "adventures.json"
QUEUE = ROOT / "data" / "reality" / "queue.json"

# Categories where money changes hands beyond an entry fee, a waiver gets signed, or the
# weather can cancel the day. These are where a missing `cost_note` / `watch` actually hurts.
RISKY = {
    "off road", "atv", "motorsport", "water", "air", "snow", "adrenaline", "diving",
    "rafting", "kayaking", "horseback", "shooting", "climbing", "hunting", "fishing",
    "boat", "flight", "camping", "haunted",
}


def needs(row: dict) -> bool:
    return not (row.get("sources") or row.get("watch"))


def urgent(row: dict) -> bool:
    if row.get("rating", 0) >= 85:
        return True
    cats = {c.strip().lower() for c in row.get("cats") or []}
    if cats & RISKY:
        return True
    text = " ".join(str(row.get(k, "")) for k in ("cost", "unique", "company")).lower()
    return any(w in text for w in ("rent", "deposit", "charter", "lesson", "overnight", "guide"))


def main() -> int:
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    missing = [r for r in rows if needs(r)]
    urgent_rows = [r for r in missing if urgent(r)]
    by_state = Counter(r["state"] for r in missing)
    total_by_state = Counter(r["state"] for r in rows)

    have_watch = sum(1 for r in rows if r.get("watch"))
    have_cost = sum(1 for r in rows if r.get("cost_note"))
    have_deals = sum(1 for r in rows if r.get("deals"))
    have_src = sum(1 for r in rows if r.get("sources"))

    print(f"{len(rows)} entries, {len(missing)} have not had the review pass ({len(missing)/len(rows):.0%})")
    print(f"  watch {have_watch}  cost_note {have_cost}  deals {have_deals}  sources {have_src}")
    print(f"  urgent (rated 85+, or rental/deposit/waiver class): {len(urgent_rows)}")
    print("\nworst states by unreviewed count (share of that state):")
    for state, n in by_state.most_common(12):
        print(f"  {state:<22} {n:>4} / {total_by_state[state]:>4}  {n/total_by_state[state]:>3.0%}")

    if "--queue" in sys.argv:
        urgent_rows.sort(key=lambda r: (-r.get("rating", 0), r["state"], r["name"]))
        items = [{
            "name": r["name"], "city": r["city"], "county": r["county"],
            "state": r["state"], "rating": r.get("rating"),
            "cats": r.get("cats") or [], "cost": r.get("cost"),
        } for r in urgent_rows]
        QUEUE.parent.mkdir(parents=True, exist_ok=True)
        QUEUE.write_text(json.dumps({"count": len(items), "items": items}, indent=1), encoding="utf-8")
        print(f"\nwrote {QUEUE.relative_to(ROOT)} with {len(items)} items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
