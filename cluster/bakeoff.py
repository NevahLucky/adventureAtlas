#!/usr/bin/env python3
"""Score model backends against the atlas itself.

The atlas already holds a hand-read set of entries for every county it covers, so it is a
reference answer: run a backend on that county's evidence packet, then ask how many of the
entries we already publish it recovered. Recall against the atlas, plus how many novel names it
adds and how many of those survive validation, is a fair proxy for "is this model good enough",
and it costs one packet per county.

  python3 cluster/bakeoff.py                        # every provider in cluster/providers.json
  python3 cluster/bakeoff.py --only local-qwen9b
  python3 cluster/bakeoff.py --packets 'data/evidence/south-carolina-fairfield*.json'
  python3 cluster/bakeoff.py --env-file ~/.atlas.env

Keys are read from the environment or from an env file, never from the command line, so a key
never lands in shell history or in this file. A provider whose key is missing is reported as
skipped rather than failing the run.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKER = ROOT / "cluster" / "atlas_research.py"


def load_env(path: Path) -> None:
    if not path or not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\b(the|a|an|of|at|and|county|state|park|inc|llc)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def match(a: str, b: str, cutoff: float = 0.78) -> bool:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= cutoff


def atlas_entries() -> dict[tuple[str, str], list[str]]:
    rows = json.loads((ROOT / "data" / "adventures.json").read_text(encoding="utf-8"))
    out: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        out.setdefault((r["state"], r["county"]), []).append(r["name"])
    return out


def run_provider(p: dict, packet: Path, outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    # An empty output directory per run, otherwise a failed call still scores the entries a
    # previous run left behind and reports a recall that this run never earned.
    for old in outdir.glob("*.json"):
        old.unlink()
    cmd = [sys.executable, str(WORKER), "--packet", str(packet), "--mode", "discover",
           "--out", str(outdir), "--base-url", p["base_url"], "--model", p["model"]]
    if p.get("num_ctx"):
        cmd += ["--num-ctx", str(p["num_ctx"])]
    if p.get("max_tokens"):
        cmd += ["--max-tokens", str(p["max_tokens"])]
    env = dict(os.environ)
    if p.get("extra_rules"):
        env["ATLAS_EXTRA_RULES"] = p["extra_rules"]
    if p.get("extra_body"):
        env["ATLAS_EXTRA_BODY"] = json.dumps(p["extra_body"])
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)
    elapsed = time.time() - t0
    kept, dropped = [], []
    for line in r.stdout.splitlines():
        m = re.search(r"(\d+) kept, (\d+) dropped", line)
        if m:
            kept_n, dropped_n = int(m.group(1)), int(m.group(2))
            break
    else:
        kept_n = dropped_n = 0
    drops = [l.strip()[len("drop: "):] for l in r.stdout.splitlines() if l.strip().startswith("drop:")]
    found = []
    for f in outdir.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for e in (d if isinstance(d, list) else []):
            if e.get("name"):
                found.append(e["name"])
    return {"ok": r.returncode == 0, "seconds": round(elapsed, 1), "kept": kept_n,
            "dropped": dropped_n, "drops": drops, "names": found,
            "err": (r.stderr or "")[-300:] if r.returncode != 0 else ""}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--providers", default=str(ROOT / "cluster" / "providers.json"))
    ap.add_argument("--packets", default="data/evidence/*.json")
    ap.add_argument("--only", default=None)
    ap.add_argument("--env-file", default="~/.atlas.env")
    ap.add_argument("--out", default=str(ROOT / "cluster" / "bakeoff"))
    a = ap.parse_args()

    load_env(Path(os.path.expanduser(a.env_file)))
    providers = json.loads(Path(a.providers).read_text(encoding="utf-8"))
    if a.only:
        providers = [p for p in providers if p["name"] == a.only]
    import glob as globmod
    pattern = a.packets if os.path.isabs(a.packets) else str(ROOT / a.packets)
    packets = [Path(x) for x in sorted(globmod.glob(pattern))]
    if not packets:
        print(f"no packets match {a.packets}")
        return 1

    truth = atlas_entries()
    outroot = Path(a.out)
    results = []
    print(f"{len(packets)} packet(s), {len(providers)} provider(s)\n")
    for p in providers:
        key_env = p.get("key_env")
        if key_env and not os.environ.get(key_env):
            print(f"{p['name']:<22} skipped, {key_env} not set")
            continue
        # The worker takes its key from ATLAS_API_KEY; give each provider its own.
        if key_env:
            os.environ["ATLAS_API_KEY"] = os.environ[key_env]
        row = {"provider": p["name"], "model": p["model"], "counties": [], "kept": 0,
               "recall_hit": 0, "recall_total": 0, "novel": 0, "dropped": 0, "seconds": 0.0}
        for pkt_path in packets:
            pkt = json.loads(pkt_path.read_text(encoding="utf-8"))
            pkt["_state"], pkt["_county"] = pkt.get("state"), pkt.get("county")
            res = run_provider({**p, **pkt}, pkt_path, outroot / p["name"] / pkt_path.stem)
            gold = truth.get((pkt.get("state"), pkt.get("county")), [])
            hit = [g for g in gold if any(match(g, n) for n in res["names"])]
            novel = [n for n in res["names"] if not any(match(g, n) for g in gold)]
            row["counties"].append({"packet": pkt_path.stem, "kept": res["kept"],
                                    "gold": len(gold), "recovered": len(hit),
                                    "novel": len(novel), "error": res["err"], "seconds": res["seconds"],
                                    "drops": res["drops"][:5], "ok": res["ok"]})
            row["kept"] += res["kept"]
            row["recall_hit"] += len(hit)
            row["recall_total"] += len(gold)
            row["novel"] += len(novel)
            row["dropped"] += res["dropped"]
            row["seconds"] += res["seconds"]
            print(f"{p['name']:<22} {pkt_path.stem:<34} kept {res['kept']:>2}  "
                  f"recovered {len(hit)}/{len(gold)}  novel {len(novel)}  {res['seconds']:>5.0f}s"
                  + ("" if res["ok"] else f"  FAILED {res['err'].strip()[:110]}"))
        rec = (row["recall_hit"] / row["recall_total"] * 100) if row["recall_total"] else 0
        row["recall_pct"] = round(rec, 1)
        results.append(row)
        print(f"{'':<22} {'TOTAL':<34} kept {row['kept']:>2}  "
              f"recall {rec:.0f}%  novel {row['novel']}  {row['seconds']:.0f}s\n")

    ran = [r for r in results if r["kept"] or r["recall_total"]]
    if not ran:
        # Nothing scored means nothing to compare: keep the last real baseline instead of
        # overwriting it with a run where every key was simply absent.
        print("no provider ran, results.json left alone")
        return 0
    outroot.mkdir(parents=True, exist_ok=True)
    # Merge by provider so scoring one lane does not erase the others; a bakeoff is only useful as
    # a table, and rerunning a single provider should replace only that provider's row.
    prev = {}
    rp = outroot / "results.json"
    if rp.exists():
        try:
            for row in json.loads(rp.read_text(encoding="utf-8")):
                prev[row.get("provider")] = row
        except Exception:
            prev = {}
    for row in results:
        prev[row["provider"]] = row
    merged = sorted(prev.values(), key=lambda r: -r.get("recall_pct", 0))
    rp.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    print(f"written {outroot / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
