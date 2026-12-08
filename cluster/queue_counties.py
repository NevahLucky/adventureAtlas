#!/usr/bin/env python3
"""Build the county work queue that the Slurm array indexes.

One line per county that needs work, in priority order:

  <mode>|<state>|<county>|<have>|<floor>

  discover   the county is under its floor, or has 0 entries
  reality    the county is covered but has high-rated entries with no review pass

The array task takes its line by index, so the file must be stable while a job runs. Regenerate
it only between submits.

  python3 cluster/queue_counties.py                 # print a summary
  python3 cluster/queue_counties.py --write         # write cluster/queue.txt
  python3 cluster/queue_counties.py --write --state South Carolina
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from floors import floor_for  # noqa: E402


def main() -> int:
    rows = json.loads((ROOT / "data" / "adventures.json").read_text(encoding="utf-8"))
    pop = json.loads((ROOT / "data" / "county-pop.json").read_text(encoding="utf-8"))

    have: Counter = Counter()
    unreviewed_hi: Counter = Counter()
    names: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in rows:
        k = (r["state"], r["county"])
        have[k] += 1
        if not r.get("sources") and (r.get("rating") or 0) >= 80:
            unreviewed_hi[k] += 1
        names[k].append(r["name"])

    state_filter = None
    if "--state" in sys.argv:
        state_filter = sys.argv[sys.argv.index("--state") + 1]

    lines, modes = [], Counter()
    for key in sorted(pop):
        state, county = key.split("|", 1)
        if state_filter and state != state_filter:
            continue
        f = floor_for(state, county)
        n = have.get((state, county), 0)
        if n < f:
            lines.append(f"discover|{state}|{county}|{n}|{f}")
            modes["discover"] += 1
        elif unreviewed_hi.get((state, county)):
            lines.append(f"reality|{state}|{county}|{n}|{f}")
            modes["reality"] += 1

    print(f"{len(lines)} counties queued: {dict(modes)}")
    print(f"  counties with zero entries: {sum(1 for k in pop if not have.get(tuple(k.split('|', 1)), 0))}")
    if "--write" in sys.argv:
        out = ROOT / "cluster" / "queue.txt"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {out} ({len(lines)} lines)")
    else:
        for x in lines[:10]:
            print(" ", x)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
