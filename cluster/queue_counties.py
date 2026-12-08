#!/usr/bin/env python3
"""Build the two work queues that the Slurm arrays index.

  cluster/queue.txt           discovery, one line per county, ALL 3,143 of them
  cluster/queue_reality.txt   the review pass, one line per county that has unreviewed entries

Line format:  <mode>|<state>|<county>|<have>|<floor>

Discovery modes:
  recheck    the county already has entries, so it goes back on the list for a clean second
             sweep. Reaching the floor only ever meant the first pass stopped searching, not
             that the county was empty. Same packet rules, existing names passed in as
             do-not-repeat, and the prompt asks what the first pass missed. This is every
             county currently carried by the site, 1,279 of them.
  discover   nothing at all yet. 1,864 counties.

Order is deliberate. Recheck counties come first, biggest first, because those are the pages
people are already reading and a hole there is visible. Then the empty and thin counties, most
populated floor first.

The array task takes its line by index, so the file must be stable while a job runs. Regenerate
between submits, never during.

  python3 cluster/queue_counties.py                  # summary, nothing written
  python3 cluster/queue_counties.py --write          # both queue files
  python3 cluster/queue_counties.py --write --state South Carolina
  python3 cluster/queue_counties.py --write --reality-only
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from floors import floor_for  # noqa: E402


def arg(flag: str, default=None):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def main() -> int:
    rows = json.loads((ROOT / "data" / "adventures.json").read_text(encoding="utf-8"))
    pop = json.loads((ROOT / "data" / "county-pop.json").read_text(encoding="utf-8"))

    have: Counter = Counter()
    unreviewed: Counter = Counter()
    for r in rows:
        k = (r["state"], r["county"])
        have[k] += 1
        if not r.get("sources") and not r.get("watch"):
            unreviewed[k] += 1

    # Every place a previous round actually worked, whether or not it kept anything. A county
    # that was researched and yielded nothing is still a county to double check, not a county
    # to treat as untouched.
    worked = set(have)
    for f in (ROOT / "data" / "regions").glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for e in (d if isinstance(d, list) else d.get("entries", [])):
            if e.get("state") and e.get("county"):
                worked.add((e["state"], e["county"]))

    state_filter = arg("--state")

    recheck, discover, reality = [], [], []
    for key in sorted(pop):
        state, county = key.split("|", 1)
        if state_filter and state != state_filter:
            continue
        n = have.get((state, county), 0)
        f = floor_for(state, county)
        # Anything with entries gets the second sweep, whether or not it clears the floor: the
        # floor is what the first pass stopped at, so every covered county is a candidate for
        # having stopped early. Only a county with nothing at all is a first pass.
        if (state, county) in worked:
            recheck.append((n, f, state, county))
        else:
            discover.append((n, f, state, county))
        if unreviewed.get((state, county)):
            reality.append((unreviewed[(state, county)], n, state, county))

    # Recheck first and biggest first: the counties already carried by the site.
    recheck.sort(key=lambda x: (-x[0], x[2], x[3]))
    discover.sort(key=lambda x: (-x[1], -x[0], x[2], x[3]))
    reality.sort(key=lambda x: (-x[0], -x[1], x[2], x[3]))

    q1 = [f"recheck|{s}|{c}|{n}|{f}" for n, f, s, c in recheck]
    q1 += [f"discover|{s}|{c}|{n}|{f}" for n, f, s, c in discover]
    q2 = [f"reality|{s}|{c}|{n}|{f}" for u, n, s, c in reality]

    popset = {tuple(k.split("|", 1)) for k in pop}
    odd = sorted(k for k in worked if k not in popset)
    print(f"discovery queue: {len(q1)} counties  (recheck {len(recheck)}, discover {len(discover)})")
    print(f"  worked but yielding nothing: {sum(1 for n, _, _, _ in recheck if n == 0)} "
          f"counties ({', '.join(f'{s}/{c}' for n, _, s, c in recheck if n == 0) or 'none'})")
    if odd:
        print(f"  not county keys, left out of the queue: {', '.join(f'{s}/{c}' for s, c in odd)}")
    print(f"  recheck entries: {sum(n for n, _, _, _ in recheck)}   discover counties with 0 entries: "
          f"{sum(1 for n, _, _, _ in discover if n == 0)}")
    print(f"reality queue:   {len(q2)} counties carrying {sum(u for u, _, _, _ in reality)} unreviewed entries")

    if "--write" in sys.argv:
        if "--reality-only" not in sys.argv:
            (ROOT / "cluster" / "queue.txt").write_text("\n".join(q1) + "\n", encoding="utf-8")
            print(f"wrote cluster/queue.txt ({len(q1)} lines)")
        (ROOT / "cluster" / "queue_reality.txt").write_text("\n".join(q2) + "\n", encoding="utf-8")
        print(f"wrote cluster/queue_reality.txt ({len(q2)} lines)")
    else:
        for x in (q1[:6] + ["..."] + q2[:3]):
            print(" ", x)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
