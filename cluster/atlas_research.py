#!/usr/bin/env python3
"""One research worker: turn an evidence packet into atlas entries, or into reality patches.

Runs anywhere that can reach an OpenAI-compatible chat endpoint. On Palmetto that is the
RCD LLM service at https://llm.rcd.clemson.edu/v1 (see cluster/README.md). Off-cluster it is
whatever you point --base-url at, including a local Ollama at http://127.0.0.1:11434/v1.

It never touches the network for research. The evidence packet is the boundary: a JSON file
of fetched pages (operator site, review pages, local news) that some other step collected.
That split is deliberate. It keeps the model honest (it can only use what is in the packet),
it makes runs reproducible, and it means the expensive part can be re-run for free while you
fix a prompt.

  python3 cluster/atlas_research.py --packet evidence/sc/fairfield.json --out data/regions
  python3 cluster/atlas_research.py --packet evidence/sc/fairfield.json --mode reality

Modes:
  discover   write new entries for the county
  reality    read existing entries in the packet and draft watch / cost_note / deals / sources

Validation is strict on purpose. An entry that fails validation is printed with the reason and
dropped, never written. A county that yields nothing prints why, which is the signal that the
packet was thin rather than that the county is empty.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CATS = {
    "Physical", "Water", "Historical", "Festival", "Quirky", "Nature", "Food", "Art",
    "Music", "History", "Science", "Sports", "Animals", "Air", "Snow", "Off-road",
    "Motorsport", "Maker", "Wellness", "Spiritual", "Games", "Performance", "Rail",
    "Cycling", "Community", "Haunted", "Fishing", "Camping", "Architecture", "Literature",
}

SYSTEM = """You are a researcher for Waypoint, an atlas of adventures worth a drive. You are
given a packet of fetched web pages about one county. You may use only facts in the packet.

Write entries that would make a curious friend glad they went. The test is one visit: is this
worth a detour, a fee, an afternoon? A bench is not. A bench with a story nobody else has is.

Hard rules:
- There is no maximum number of entries. Do not stop at five, ten or twenty. Write every
  qualifying place the packet supports. A resort county may hold ninety; a farm county may
  hold six. Write what is there and then stop, not before.
- Never invent a fact, a price, a date or a discount. If the packet does not say, leave the
  field null or omit the entry.
- Read the reviews, not just the brochure. If reviewers report a safety problem, an
  unenforced rule, a hidden fee, a deposit held for days, a rough access road, or staff
  trouble, that belongs in "watch". One complaint is an anecdote; several similar complaints
  are a finding. Quote the pattern, not a person.
- Separate the headline price from the real cost. If entry and rental are bought separately,
  say so in "cost_note". Include deposits, parking, required gear, late fees.
- Put published discounts in "deals": resident rates, military, midweek, multi-day passes,
  annual passes with the break-even. No rumour, no invented Wednesday special.
- "sources" must be URLs that appear in the packet, attached to the claims they support.
- "unique" says why it is worth a flight. "buzz" says what reviewers actually say, including
  the split if there is one. Both are prose, two or three sentences, specific, no brochure
  adjectives.
- rating is 0 to 100, editorial: how glad a curious adult is that they went. 90+ is a
  destination. 80s is a strong afternoon. 70s is worth it if you are near. Below 70 does not
  belong in the atlas.

Return JSON only, no commentary, no code fence: {"entries": [ ... ]}"""

ENTRY_SHAPE = ("""Each entry: {
 "name": str, "city": str, "county": str, "state": str,
 "cats": [str, ...] from this exact list, and nothing else: {cats}. Use the closest fit; if
        nothing fits, the entry is probably not an adventure. Multiple allowed.
 "cost": str ("$30-$60"), "cost_num": number (midpoint per person USD),
 "dur": str ("Full day"), "dur_h": number, "dates": str, "start": str,
 "company": str, "party": str, "customer": str,
 "unique": str, "buzz": str,
 "watch": str|null, "cost_note": str|null, "deals": str|null,
 "sources": [url, ...], "rating": int
}""").replace("{cats}", ", ".join(sorted(CATS)))

REALITY_SYSTEM = """You are the second-pass editor for Waypoint. The discovery pass already
wrote these entries. Your job is what happens when someone actually goes.

Read the packet: the operator's rules and pricing pages, and the review pages, one-star
reviews first, then the four-star ones that mention a catch, then management's replies.

For each entry return:
 "watch": what reviews warn about. Safety, enforcement, access, staff, the gap between
          marketing and the visit. Name the failure mode and who it affects. If the trouble
          is limited to one crowd or one part of the site, say that. Use only what the packet
          supports; if one review says it and nothing else does, say one review says it.
 "cost_note": what the day actually costs beyond the headline price, including deposits and
          how long they are held, rentals bought separately, parking, required gear, fees.
 "deals": published discounts only, with the condition (resident, military, weekday, multi-day,
          annual break-even). Null if the packet shows none.
 "sources": three to five URLs from the packet, primary first.

If the packet does not support a claim, return null rather than a plausible sentence. Null is
a valid, useful answer. Return JSON only: {"patches": [{"name": str, "set": {...}}]}"""


def post_json(url: str, payload: dict, key: str, timeout: int = 180) -> dict:
    """POST to an OpenAI-compatible endpoint, retrying the failures that mean "not now".

    A free lane answers 429 or 503 under load often enough that one attempt would look like a bad
    model rather than a busy afternoon, which is exactly the wrong conclusion to draw in a bakeoff.
    """
    last = None
    for attempt in range(1, 6):
        req = urllib.request.Request(
            url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key.strip()}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            last = f"HTTP {e.code}: {body}"
            if e.code not in (408, 409, 429, 500, 502, 503, 504) or attempt == 5:
                raise RuntimeError(last)
            wait = int(e.headers.get("Retry-After") or 0) or min(60, 10 * 2 ** (attempt - 1))
            print(f"  {e.code} on attempt {attempt}, waiting {wait}s: {body[:120]}", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(last or "no attempt made")


def post_ollama(base: str, body: dict, timeout: int = 600) -> dict:
    """Ollama's native endpoint, which is the only one that honours num_ctx, format and think."""
    req = urllib.request.Request(
        base.rstrip("/").replace("/v1", "") + "/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def chat(base: str, key: str, model: str, system: str, user: str, temperature: float,
         num_ctx: int = 0, max_tokens: int = 0) -> str:
    # ATLAS_EXTRA_RULES lets a weaker backend be steered without editing this file, e.g. when a
    # small local model answers with a summary instead of a list of entries.
    extra = os.environ.get("ATLAS_EXTRA_RULES", "").strip()
    if extra:
        system = system + "\n\n" + extra
    local = "127.0.0.1" in base or "localhost" in base
    body = {
        "model": model,
        "temperature": temperature,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if max_tokens:
        body["max_tokens"] = max_tokens
    # ATLAS_EXTRA_BODY carries provider switches that are not part of the OpenAI shape, the most
    # important being turning off a reasoning model's thinking so the token budget goes to JSON
    # instead of to an essay that never reaches the answer.
    extra_body = os.environ.get("ATLAS_EXTRA_BODY", "").strip()
    if extra_body:
        try:
            extra = json.loads(extra_body)
            if isinstance(extra, dict):
                body.update(extra)
        except Exception:
            print(f"  ATLAS_EXTRA_BODY is not JSON, ignored: {extra_body[:60]}", file=sys.stderr)
    if num_ctx:
        body["options"] = {"num_ctx": num_ctx}
    if local:
        # A small local model will wrap JSON in prose or spend the budget thinking unless both
        # of these are set, and Ollama only reads them on its own endpoint.
        body["stream"] = False
        body["format"] = "json"
        body["think"] = False
        body["options"] = {"num_ctx": num_ctx or 16384}
        body["options"]["num_predict"] = max_tokens or 3000
    last = None
    for attempt in range(4):
        try:
            if local:
                out = post_ollama(base, body)
                return out["message"]["content"]
            out = post_json(base, body, key)
            return out["choices"][0]["message"]["content"]
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError, TimeoutError) as e:
            detail = ""
            if isinstance(e, urllib.error.HTTPError):
                detail = e.read()[:300].decode("utf-8", "replace")
            last = f"{type(e).__name__}: {e} {detail}"
            time.sleep(2 ** attempt * 2)
    raise RuntimeError(f"model call failed after 4 attempts: {last}")


def extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in model output")


def in_corpus(name: str, corpus: str) -> bool:
    """Every distinctive word of the name must appear in the packet text."""
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 2]
    if not words:
        return False
    return all(w in corpus for w in words)


def validate(entries: list, packet: dict) -> tuple[list, list[str]]:
    corpus = " ".join(d.get("text", "") for d in packet["docs"]).lower()
    urls = {d["url"] for d in packet["docs"]}
    ok, why = [], []
    for e in entries:
        name = str(e.get("name", "")).strip()
        if not name:
            why.append("entry with no name")
            continue
        if not in_corpus(name, corpus):
            why.append(f"{name}: name does not appear in the evidence packet")
            continue
        missing = [k for k in ("city", "county", "state", "cats", "cost", "cost_num", "dur",
                               "dur_h", "dates", "start", "company", "party", "customer",
                               "unique", "buzz", "rating") if e.get(k) in (None, "", [])]
        if missing:
            why.append(f"{name}: missing {', '.join(missing)}")
            continue
        try:
            e["rating"] = int(e["rating"])
            e["cost_num"] = float(e.get("cost_num") or 0)
            e["dur_h"] = float(e.get("dur_h") or 0)
        except (TypeError, ValueError):
            why.append(f"{name}: rating/cost_num/dur_h not numeric")
            continue
        if not 60 <= e["rating"] <= 97:
            why.append(f"{name}: rating {e['rating']} outside 60-97")
            continue
        cats = [c for c in (e.get("cats") or []) if c in CATS]
        if not cats:
            why.append(f"{name}: no valid category")
            continue
        e["cats"] = cats
        src = [u for u in (e.get("sources") or []) if u in urls]
        if e.get("watch") and not src:
            why.append(f"{name}: has a warning but no source URL from the packet")
            continue
        e["sources"] = src or list(urls)[:2]
        e.setdefault("state", packet["state"])
        e.setdefault("county", packet["county"])
        e.setdefault("watch", None)
        e.setdefault("cost_note", None)
        e.setdefault("deals", None)
        ok.append(e)
    return ok, why


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packet", required=True, help="evidence packet JSON")
    ap.add_argument("--out", default="data/regions", help="directory for discovery output")
    ap.add_argument("--mode", choices=("discover", "recheck", "reality"), default="discover")
    # Local servers need the context window stated or Ollama spills the model to CPU at its
    # default 4096/65536 and a request can run for minutes. Hosted providers reject nothing here
    # because both keys are omitted unless asked for.
    ap.add_argument("--num-ctx", type=int, default=0, help="context window for local servers (e.g. 16384)")
    ap.add_argument("--max-tokens", type=int, default=0, help="cap on the reply, 0 = provider default")
    ap.add_argument("--base-url", default=os.environ.get("ATLAS_API_BASE", "https://llm.rcd.clemson.edu/v1"))
    ap.add_argument("--model", default=os.environ.get("ATLAS_MODEL", "gemma-4-31b"))
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--max-doc-chars", type=int, default=24000, help="per-document cap")
    ap.add_argument("--dry-run", action="store_true", help="build the prompt and stop")
    a = ap.parse_args()

    packet = json.loads(Path(a.packet).read_text(encoding="utf-8"))
    docs = packet["docs"]
    corpus = "\n\n".join(
        f"[{i+1}] {d.get('kind','page')} {d['url']}\n{d.get('title','')}\n{d.get('text','')[:a.max_doc_chars]}"
        for i, d in enumerate(docs)
    )
    existing = packet.get("existing") or []
    if a.mode in ("discover", "recheck"):
        names = ", ".join(x["name"] for x in existing) or "nothing"
        if a.mode == "recheck":
            task = (f"This county already had a pass and holds {len(existing)} entries. This is the second, "
                    f"clean sweep. Do not restate them. Your job is to find what the first pass missed: read the "
                    f"packet for places it never wrote up, then return only those. If the packet genuinely holds "
                    f"nothing new, return an empty list, which is a valid answer, and do not pad.")
        else:
            task = "This is the first pass for this county."
        # OpenStreetMap's index of named places is a checklist, not evidence: use it to notice a
        # place the fetched pages happen to describe, never to write facts the packet lacks.
        cands = packet.get("candidates") or []
        cand_line = ""
        if cands:
            cand_line = (f"\nOpenStreetMap lists {len(cands)} named places inside this county: "
                         f"{', '.join(cands[:60])}.\nThat list is an index for orientation only. Do not "
                         f"write an entry from a name alone; the packet has to support every field.\n")
        user = (f"County: {packet['county']}, {packet['state']} (FIPS {packet.get('fips','?')}).\n"
                f"{task}\n"
                f"Already in the atlas here, do not repeat: {names}\n{cand_line}\n"
                f"{ENTRY_SHAPE}\n\nPacket:\n{corpus}")
        system = SYSTEM
    else:
        todo = "\n".join(f"- {x['name']} ({x.get('city','')}) rating {x.get('rating')} cost {x.get('cost')}"
                         for x in existing)
        user = (f"County: {packet['county']}, {packet['state']}.\n\nEntries to review:\n{todo}\n\n"
                f"Packet:\n{corpus}")
        system = REALITY_SYSTEM

    if a.dry_run:
        print(f"--- system ---\n{system}\n--- user ({len(user)} chars) ---\n{user[:3000]}")
        return 0

    key = os.environ.get("RCD_LLM_API_KEY", os.environ.get("ATLAS_API_KEY", ""))
    t0 = time.time()
    raw = chat(a.base_url, key, a.model, system, user, a.temperature,
               num_ctx=a.num_ctx, max_tokens=a.max_tokens)
    took = time.time() - t0
    try:
        data = extract_json(raw)
    except ValueError as e:
        print(f"FAIL {a.packet}: {e}", file=sys.stderr)
        print(raw[:1200], file=sys.stderr)
        return 2

    if a.mode in ("discover", "recheck"):
        entries, why = validate(data.get("entries") or [], packet)
        slug = re.sub(r"[^a-z0-9]+", "-", f"{packet['state']}-{packet['county']}".lower()).strip("-")
        # A recheck must not overwrite the file the first pass was judged on.
        out = Path(a.out) / (f"{slug}.json" if a.mode == "discover" else f"{slug}-recheck.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        # merge_regions.py eats a bare list, not an object.
        out.write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{packet['county']}, {packet['state']}: {len(entries)} kept, {len(why)} dropped, "
              f"{took:.0f}s, {a.model} -> {out}")
        for w in why:
            print("  drop:", w)
    else:
        urls = {d["url"] for d in docs}
        patches = []
        for p in data.get("patches") or []:
            s = p.get("set") or {}
            s = {k: v for k, v in s.items() if k in {"watch", "cost_note", "deals", "sources", "buzz", "unique"}}
            if isinstance(s.get("sources"), list):
                s["sources"] = [u for u in s["sources"] if u in urls]
            if s.get("watch") and not s.get("sources"):
                print("  drop:", p.get("name"), "- warning without a packet source")
                continue
            if not s:
                continue
            patches.append({"name": p["name"], "state": packet["state"], "set": s})
        slug = re.sub(r"[^a-z0-9]+", "-", f"{packet['state']}-{packet['county']}".lower()).strip("-")
        out = ROOT / "data" / "reality" / f"patches-{slug}.json"
        out.write_text(json.dumps({"patches": patches}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{packet['county']}, {packet['state']}: {len(patches)} patches, {took:.0f}s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
