#!/usr/bin/env python3
"""Apply review-pass ("what it is actually like") fields to existing entries.

The research rounds are append-only: merge_regions.py skips a name it already
has. That is right for discovery and wrong for the second pass, where the job
is to go back over an entry and record what reviewers actually report (safety,
enforcement, the real all-in cost, discounts). This script is that path.

Patches live in data/reality/patches.json:

  {"patches": [
     {"name": "Carolina Adventure World", "state": "South Carolina",
      "set": {"watch": "...", "cost_note": "...", "deals": "...",
              "sources": ["https://..."]},
      "note": "review pass 2026-12-08"}
  ]}

Rules enforced here:
  * only the fields below can be set
  * sources must be non-empty http(s) URLs, because an unsourced warning is
    worse than no warning
  * a patch that matches no entry, or matches more than one, fails the run
    instead of silently doing nothing

Usage: python3 scripts/apply_reality.py [--dry-run]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "adventures.json"
REALITY = ROOT / "data" / "reality"

ALLOWED = {
    "watch",       # what reviews warn about: safety, enforcement, access
    "cost_note",   # what the headline price excludes / realistic all-in
    "deals",       # discounts, free days, passes, resident rates
    "sources",     # list of URLs the claims come from
    "buzz",        # rewritten word-of-mouth, now grounded
    "unique",      # rewritten description when the old one oversold it
    "cost", "cost_num", "dur", "dur_h", "dates", "party", "customer",
    "rating",
}
REQUIRED_WHEN_PRESENT = {"sources"}


def key(name: str, state: str) -> tuple[str, str]:
    return (name.strip().lower(), state.strip().lower())


def main() -> int:
    dry = "--dry-run" in sys.argv
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    patches = []
    for path in sorted(REALITY.glob("patches*.json")):
        patches += json.loads(path.read_text(encoding="utf-8")).get("patches", [])
        print(f"  {path.name}: {len(patches)} so far")

    index: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        index.setdefault(key(r["name"], r["state"]), []).append(r)

    applied, errors = 0, []
    for p in patches:
        name, state = p.get("name", ""), p.get("state", "")
        setter = p.get("set") or {}
        bad = set(setter) - ALLOWED
        if bad:
            errors.append(f"{name}: unknown fields {sorted(bad)}")
            continue
        if "sources" in setter:
            src = setter["sources"]
            if not isinstance(src, list) or not src or not all(str(u).startswith("http") for u in src):
                errors.append(f"{name}: sources must be a non-empty list of http(s) URLs")
                continue
        hits = index.get(key(name, state), [])
        if len(hits) != 1:
            errors.append(f"{name} ({state}): matched {len(hits)} entries")
            continue
        row = hits[0]
        for k, v in setter.items():
            if isinstance(v, str):
                v = v.strip()
            row[k] = v
        applied += 1
        print(f"  patched {name} ({state}): {', '.join(sorted(setter))}")

    if errors:
        print("\n".join("FAIL " + e for e in errors), file=sys.stderr)
        return 1
    if not dry:
        DATA.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{'would patch' if dry else 'patched'} {applied} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
