#!/usr/bin/env python3
"""Collect an evidence packet for one county: the pages the model is allowed to read.

Two ways in:

  # search (needs a key: TAVILY_API_KEY or BRAVE_API_KEY)
  python3 cluster/fetch_evidence.py --state "South Carolina" --county Fairfield --mode discover

  # explicit list, no key needed
  python3 cluster/fetch_evidence.py --state "South Carolina" --county Fairfield \
      --urls cluster/seeds/fairfield.txt

Output: data/evidence/<state>-<county>.json, which is what atlas_research.py eats.

This runs where there is internet. On Palmetto that may be a login node, a data transfer node,
or your laptop; it does not need a GPU and it does not need the model. Keep it off the login
node anyway if you are pulling hundreds of pages: run it as a small array job on a partition
that has egress, or do it at home and rsync the packets up.

The packet is deliberately dumb: url, kind, title, text. No summaries, no model. When a run
produces bad entries you re-read the packet and see whether the fault was the search, the
fetch, or the prompt.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")

DISCOVER_QUERIES = [
    '"{county} County" {state} things to do off the beaten path',
    '"{county} County" {state} museum historical society',
    '"{county} County" {state} state park wildlife refuge hiking',
    '"{county} County" {state} fairground festival annual event',
    '"{county} County" {state} ATV OR shooting range OR climbing OR kayak rental',
    '"{county} County" {state} oldest restaurant diner barbecue',
]

RECHECK_QUERIES = [
    '"{county} County" {state} hidden gems locals know about',
    '"{county} County" {state} things to do with kids rainy day',
    '"{county} County" {state} farm tour OR workshop OR class booking',
    '"{county} County" {state} music venue OR theater OR dance hall',
]

REALITY_QUERIES = [
    '"{county} County" {state} attraction reviews complaints',
    'site:tripadvisor.com "{county} County" {state}',
    '"{county} County" {state} rental deposit fee rules',
]

REVIEW_HOSTS = ("tripadvisor.", "yelp.", "google.", "reddit.", "facebook.")


class Text(HTMLParser):
    """Crude but dependency-free: drop script/style, keep text, keep the title."""
    SKIP = {"script", "style", "noscript", "svg", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.main: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False
        self._in_main = 0
        self.saw_main = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag in ("main", "article"):
            self._in_main += 1
            self.saw_main = True
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in ("main", "article") and self._in_main:
            self._in_main -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip() + " "
        elif not self._skip and data.strip():
            self.parts.append(data.strip())
            if self._in_main:
                self.main.append(data.strip())

    def text(self) -> str:
        # Whole-page text is mostly navigation on modern sites; prefer the main content
        # when the page marks it, and fall back to the body when it does not.
        raw = " ".join(self.main if self.saw_main and len(" ".join(self.main)) > 500 else self.parts)
        raw = re.sub(r"\s{2,}", " ", raw)
        return raw.strip()


def get(url: str, timeout: int = 25) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(1_500_000)
        ctype = r.headers.get("Content-Type", "")
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        return url.rsplit("/", 1)[-1], ""  # skip PDFs; the reader handles them separately
    p = Text()
    p.feed(raw.decode("utf-8", "replace"))
    return p.title.strip(), p.text()


def search_tavily(q: str, n: int = 6) -> list[str]:
    body = json.dumps({"api_key": os.environ["TAVILY_API_KEY"], "query": q,
                       "max_results": n, "search_depth": "basic"}).encode()
    req = urllib.request.Request("https://api.tavily.com/search", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.loads(r.read())
    return [x["url"] for x in out.get("results", [])]


def search_brave(q: str, n: int = 6) -> list[str]:
    url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": q, "count": n})
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "X-Subscription-Token": os.environ["BRAVE_API_KEY"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.loads(r.read())
    return [x["url"] for x in out.get("web", {}).get("results", [])]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--county", required=True)
    ap.add_argument("--fips", default="")
    ap.add_argument("--mode", choices=("discover", "recheck", "reality"), default="discover")
    ap.add_argument("--urls", help="file with one URL per line")
    ap.add_argument("--max-pages", type=int, default=14)
    ap.add_argument("--max-chars", type=int, default=14000)
    a = ap.parse_args()

    slug = re.sub(r"[^a-z0-9]+", "-", f"{a.state}-{a.county}".lower()).strip("-")
    # One packet per county per mode: a recheck or review pass must not clobber the packet the
    # discovery run was judged on.
    suffix = "" if a.mode == "discover" else f"-{a.mode}"
    out = ROOT / "data" / "evidence" / f"{slug}{suffix}.json"
    out.parent.mkdir(parents=True, exist_ok=True)

    if a.urls:
        urls = [u.strip() for u in Path(a.urls).read_text().splitlines() if u.strip() and not u.startswith("#")]
    else:
        if os.environ.get("TAVILY_API_KEY"):
            search = search_tavily
        elif os.environ.get("BRAVE_API_KEY"):
            search = search_brave
        else:
            print("no TAVILY_API_KEY or BRAVE_API_KEY, and no --urls given", file=sys.stderr)
            return 2
        if a.mode == "reality":
            qs = REALITY_QUERIES
        elif a.mode == "recheck":
            qs = DISCOVER_QUERIES + RECHECK_QUERIES
        else:
            qs = DISCOVER_QUERIES
        urls = []
        for q in qs:
            try:
                for u in search(q.format(county=a.county, state=a.state)):
                    if u not in urls:
                        urls.append(u)
            except Exception as e:  # a dead query should not kill the packet
                print(f"  search failed: {q[:50]}... {e}", file=sys.stderr)

    docs, seen = [], set()
    for u in urls:
        if len(docs) >= a.max_pages:
            break
        host_key = urllib.parse.urlsplit(u).netloc
        if u in seen:
            continue
        seen.add(u)
        try:
            title, text = get(u)
        except Exception as e:
            print(f"  skip {u}: {e}", file=sys.stderr)
            continue
        if len(text) < 400:
            print(f"  skip {u}: only {len(text)} chars of text", file=sys.stderr)
            continue
        kind = "review" if any(h in host_key for h in REVIEW_HOSTS) else "operator"
        docs.append({"url": u, "kind": kind, "title": title[:160], "text": text[:a.max_chars]})
        print(f"  {len(text):>7} chars  {kind:<8} {u[:90]}")

    existing = []
    if a.mode in ("reality", "recheck"):
        rows = json.loads((ROOT / "data" / "adventures.json").read_text(encoding="utf-8"))
        existing = [{"name": r["name"], "city": r["city"], "rating": r.get("rating"), "cost": r.get("cost")}
                    for r in rows if r["state"] == a.state and r["county"] == a.county]

    packet = {"county": a.county, "state": a.state, "fips": a.fips,
              "fetched": __import__("datetime").date.today().isoformat(),
              "mode": a.mode, "docs": docs, "existing": existing}
    out.write_text(json.dumps(packet, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(docs)} pages -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
