# Running the atlas on Palmetto

This is the unattended version: a queue of counties, one Slurm array task per county, a model
that writes entries from a packet of fetched pages, strict validation, and a merge you run
locally before anything is published.

Nothing here needs a GPU. That is the first thing to get straight, because the "Palmetto has
Ollama" version of this plan does.

---

## 1. What Palmetto actually offers

**There is a sanctioned model service, and it is free.** Clemson RCD runs an OpenAI-compatible
inference endpoint at `https://llm.rcd.clemson.edu/v1` with open-weight models, served on RCD
hardware. It is the supported way to run a model on Palmetto, it needs no GPU allocation, and
it is reachable from compute nodes because it is on the Clemson network.

- Overview, models and how to call it: <https://docs.rcd.clemson.edu/llm/>
- Access: <https://docs.rcd.clemson.edu/llm/access/> — a ColdFront allocation sponsored by a
  faculty member, then an API key
- Model list and API examples: <https://docs.rcd.clemson.edu/llm/models/>,
  <https://docs.rcd.clemson.edu/llm/usage/api/>

So the workflow is: submit a normal CPU array job, and have each task make HTTPS calls to that
endpoint. Two cores and 4 GB per task is plenty. Throughput comes from running many tasks at
once, not from a big node.

**About Ollama.** It is not in the RCD documentation, not in the module tree, and not on the
login nodes as far as the docs go. If it exists on some partition it is unsanctioned, and a
self-hosted `ollama serve` on a compute node is a bad fit anyway: the server dies with the job,
weights have to live in scratch, and every task would load a multi-gigabyte model before doing
any work. Run `cluster/probe.sh` on a compute node to settle it either way. If you do want a
local model later, the route is Apptainer plus a weights cache in `/scratch`, as a service job
on a GPU partition, not a login-node daemon.

**Internet egress from compute nodes is the one genuinely open question.** The FAQ says nodes
"may" have network access. Run the probe and read the egress section: it curls Wikipedia,
TripAdvisor and DuckDuckGo. If those fail, fetching has to happen where there is internet
(the login node for a handful of pages, or your laptop for a batch) and only the model calls
happen on the cluster. The job script already handles that: a missing packet is a clean skip,
not a crash.

---

## 2. The shape of the pipeline

```
cluster/queue.txt          every county, 3,143 lines: mode|state|county|have|floor
cluster/queue_reality.txt  the review pass, 1,279 lines, same format
        |
        v
cluster/atlas_job.sbatch   Slurm array, one task per line
        |
        +-- data/evidence/<state>-<county>.json     packet: url, kind, title, text
                    |
                    v
        cluster/atlas_research.py                   prompt -> model -> validate
                    |
        +-- data/regions/<state>-<county>.json      new entries  (discover mode)
        +-- data/reality/patches-<state>-<county>.json  watch/cost/deals (reality mode)
                    |
                    v
        merge_regions.py, apply_reality.py, build.py    on your machine, reviewed
                    |
                    v
        git push -> Vercel
```

The packet is the boundary. The model only ever sees pages that were fetched into a file, so a
run is reproducible, the prompt can be fixed and re-run for free, and when an entry is wrong
you can tell whether the fault was the search, the fetch or the model.

Three files do the work:

| file | job |
| --- | --- |
| `cluster/queue_counties.py` | rank every county: already worked → recheck, untouched → discover, plus a separate review-pass queue |
| `cluster/fetch_evidence.py` | build the packet. Tavily or Brave if a key is set, or a list of URLs |
| `cluster/atlas_research.py` | one model call, strict validation, write the region or patch file |

Python 3 standard library only. No pip install, no venv, nothing to build on the cluster.

---

## 3. First run, from your live SSH session

Do the probe first. It takes ten minutes and it decides everything else.

```bash
# on Palmetto, from the login node
cd ~
git clone <your fork> atlas && cd atlas      # or rsync from your machine
salloc --time=00:10:00 --cpus-per-task=1 --mem=2G
bash cluster/probe.sh
exit
```

Read four lines out of the output: the model endpoint status, the egress results, whether
`ollama` appears anywhere, and the partition names from `sinfo -s`. Then:

```bash
# 1. access: ColdFront allocation sponsored by a faculty member, then an API key
#    https://docs.rcd.clemson.edu/llm/access/
cat > ~/.atlas.env <<'EOF'
RCD_LLM_API_KEY=...
ATLAS_API_BASE=https://llm.rcd.clemson.edu/v1
ATLAS_MODEL=gemma-4-31b
# TAVILY_API_KEY=...        # only if compute nodes have egress
EOF
chmod 600 ~/.atlas.env

# 2. the queues: all 3,143 counties, plus the review backlog
python3 cluster/queue_counties.py --write
#    queue.txt          1,279 recheck + 1,864 discover
#    queue_reality.txt  1,279 counties carrying 4,385 unreviewed entries

# 3. one county, by hand, before you submit anything
python3 cluster/fetch_evidence.py --state "South Carolina" --county Fairfield \
    --urls cluster/seeds/fairfield.txt
python3 cluster/atlas_research.py --packet data/evidence/south-carolina-fairfield.json --dry-run
python3 cluster/atlas_research.py --packet data/evidence/south-carolina-fairfield.json

# 4. the arrays: double check first, then fill the blanks, then the review pass
sbatch --array=1-200%24 cluster/atlas_job.sbatch                       # recheck (lines 1-1279)
sbatch --array=1280-3143%24 cluster/atlas_job.sbatch                  # discover (lines 1280-3143)
ATLAS_QUEUE=cluster/queue_reality.txt sbatch --array=1-100%12 cluster/atlas_job.sbatch

# 5. watch it
squeue -u "$USER"
tail -f cluster/logs/atlas-*_1.out
```

`--dry-run` prints the exact prompt and stops. Always do that once per prompt change; it costs
nothing and it is the only way to see what the model is being told.

When tasks finish, pull the results home and go through the normal merge:

```bash
rsync -av palmetto:atlas/data/regions/ data/regions/
python3 scripts/merge_regions.py
python3 scripts/build.py
python3 scripts/audit_reality.py
git add -A && git commit && git push
```

Review before you push. The validator catches invented place names, out-of-range ratings,
missing fields and warnings without sources. It cannot catch a plausible sentence that happens
to be wrong, so read a sample every round, ideally the entries you would actually visit.

---

## 3b. The double check

Every county already carried by the site, 1,279 of them, is back in the queue as a `recheck`.
The reason is in the mode's name: clearing a floor only ever recorded that the first pass
stopped searching. The recheck uses the same packet rules with four extra queries aimed at
what listicles miss (locals' places, rainy-day options, workshops and classes, music venues),
passes the 4,387 existing names in as do-not-repeat, and asks the model for what the first pass
missed. Returning nothing is a valid answer and the prompt says so, so a saturated county costs
one call and closes clean.

Recheck output goes to `data/regions/<state>-<county>-recheck.json`, so it never overwrites the
file the first pass was judged on, and `fetch_evidence.py` writes `-recheck` packets so the
discovery packet stays as it was. Merging is unchanged: existing names are skipped, new names
land. In the queue, recheck lines come first, biggest county first, because those are the pages
people are already reading.

## 4. Sizing, honestly

- **One county, one call.** A 31B model at this prompt length runs 30–90 seconds. 3,143 counties
  is roughly 40–80 hours of serial model time; at 24 concurrent tasks that is two to four hours
  of wall clock, if the service keeps up. Ask RCD before you run 24 at once, and watch for 429s
  in the logs. The retry loop backs off, but being a bad citizen gets the allocation pulled.
- **Packets are small.** 10–15 pages at 14k characters each is about 200 KB, so all 3,143
  counties is roughly 600 MB. `/scratch` and your home quota both handle that; keep the packets
  anyway, they are the audit trail.
- **Start with one state.** South Carolina is 46 counties and a good calibration: it has the
  entries you know by heart, so you can judge the output. Then a resort state, because that is
  where the no-cap rule gets tested. Then scale.
- **The reality pass is a different queue.** It reviews entries that already exist rather than
  finding new ones, so it needs packets built with `--mode reality`, which look for reviews and
  rules pages instead of attractions. 4,271 entries have not had it yet; the top 1,810 are the
  ones with a rental, a deposit, a flight or an 85+ rating.

---

## 5. The rules the worker enforces

These are the ones from `PLAN.md`, restated as code:

1. **No cap.** The prompt says write every qualifying place the packet supports, and names both
   ends of the range (a resort county can hold ninety, a farm county six) so the model has no
   number to anchor on.
2. **Saturation, not a target.** A county stops when the packet stops yielding. The floor in
   `scripts/floors.py` decides whether the county counts as visited; it never decides when to
   stop.
3. **Evidence only.** Every entry name must appear verbatim in the packet text. A model that
   hallucinates a zipline park gets its entry dropped with the reason printed.
4. **A warning needs a source.** `watch` without a `sources` URL from the packet is rejected
   before it reaches `data/`.
5. **The second pass is separate.** Discovery writes entries. `reality` mode writes
   `watch`/`cost_note`/`deals` patches for entries that already exist, applied by
   `scripts/apply_reality.py`, which fails loudly on a patch that matches no entry or two.

---

## 6. Going worldwide

The county queue is US-specific only in its file name. The world version is the same three
steps with a different administrative spine:

- **Boundaries.** Use OSM administrative boundaries (or GADM) at admin-2 for most countries,
  admin-3 where admin-2 is a province the size of a state. The unit should be small enough that
  a person could see all of it in a day.
- **Population and density.** Keep a floor, but make it per-country and coarse. A floor is a
  scheduling heuristic, and a Norwegian municipality of 4,000 people is not a Mississippi
  county of 4,000.
- **Language.** The packet carries the pages in the local language and the prompt asks for
  English output, naming the place in both scripts on first mention. Model choice matters more
  here than anywhere else; test on a country you know before running a continent.
- **Sources that exist.** TripAdvisor is thin outside the US and Europe. The equivalents are
  national tourism boards, Naver/Kakao place pages in Korea, Tabelog in Japan, local Facebook
  groups almost everywhere. The `kind` field in the packet is where that gets recorded.

Nothing in the pipeline assumes counties, states or English. It assumes a packet per unit, a
queue of units, and a merge step a human runs.

---

## 7. What was verified, and what needs the cluster

Verified locally, on this machine, with a stub model endpoint:

- the worker's full path: packet → prompt → JSON → validation → region file that
  `merge_regions.py` accepts without changes
- the validator's refusals: an invented place name, a missing required field, a warning with no
  source, an out-of-range rating
- reality mode writing `patches-*.json`, and `apply_reality.py` rejecting a sourced-less warning
- `fetch_evidence.py` against real pages (Carolina Adventure World's passes, rules and rentals)

Not verified, because it needs the cluster and your allocation:

- the exact model id and whether `gemma-4-31b` is the right default for your allocation
- egress from compute nodes
- whether Ollama exists anywhere on the system
- throughput and rate limits of the RCD service at 24 concurrent tasks

Run the probe, then run one county by hand, then submit twenty tasks, not four hundred.

## 5. Running it without the cluster

The worker does not care who serves the model. Point it at the laptop and it runs today, free,
with no account:

    ollama pull qwen3.5:9b
    ATLAS_EXTRA_RULES='Write every qualifying place as its own entry. Do not summarize.' \
    python3 cluster/atlas_research.py --packet data/evidence/sc-fairfield.json --mode discover \
      --out data/regions --base-url http://127.0.0.1:11434/v1 --model qwen3.5:9b \
      --num-ctx 16384 --max-tokens 3000

Local runs use Ollama's own endpoint, which is the only one that honours `--num-ctx`,
`format: json` and `think: false`. Without `--num-ctx` Ollama may spill the model to CPU at a
65k default window and a single county can take minutes instead of seconds. Measured on an
8 GB laptop 4060: 19 s per county, of which 3 s is the 9B reading a 5k-token packet and the
rest is writing. That is 16 hours for all 3,143 counties on one stream.

A 9B is not as good as a hosted 70B. It found one place in Fairfield where a person reading the
same packet finds ten, and it takes the empty answer when a recheck offers one, so use it for
the review pass or as a fallback rather than as the quality bar.
