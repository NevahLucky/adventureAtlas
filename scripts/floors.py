#!/usr/bin/env python3
"""The depth floor for a county, in one place.

A floor is how little a county may have before the atlas counts it as unvisited. It is a
scheduling heuristic and nothing else: population says where to look first, never how much
a place is allowed to have. The ceiling is set by the county itself (see "Saturation" in
PLAN.md), so a rural county with one extraordinary thing can outrank a metro, and a resort
corridor can run to a hundred entries.

  under 50,000          8 entries
  50,000 to 249,999    14
  250,000 to 999,999   26
  1,000,000 and up     40

These are deliberately uncomfortable numbers. The old floors (5/8/12/15) were being read as
targets: Broward stopped at eleven because fifteen looked like plenty, and Florida ended up
with a third of Georgia's entries. A floor that a metro clears without trying is a cap with
extra steps.

This module is imported by gaps.py and claim.py so the audit and the assignment ledger can
never disagree about whether a county is done.

Population comes from data/county-pop.json, rebuilt by scripts/fetch_pop.py.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POP = json.loads((ROOT / "data" / "county-pop.json").read_text())

TIERS = ((1_000_000, 40), (250_000, 26), (50_000, 14), (0, 8))
DEFAULT_FLOOR = 8


def population(state: str, county: str) -> int | None:
    return POP.get(f"{state}|{county}")


def floor_for(state: str, county: str) -> int:
    pop = population(state, county)
    if pop is None:
        return DEFAULT_FLOOR
    for threshold, floor in TIERS:
        if pop >= threshold:
            return floor
    return DEFAULT_FLOOR


def label(state: str, county: str) -> str:
    pop = population(state, county)
    return f"{pop:,}" if pop is not None else "unknown"


if __name__ == "__main__":
    import sys
    for spec in sys.argv[1:]:
        state, county = spec.split("|", 1)
        print(f"{state} / {county}: {label(state, county)} people, floor {floor_for(state, county)}")
