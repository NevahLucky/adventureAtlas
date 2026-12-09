# Compute and evidence options, swept in depth

Written 2026-12-09 for the county research pipeline. Three questions in one: where the model
runs, where the fetching runs, and where the unattended batch lives. Palmetto was only ever an
answer to the first.

## What the job actually costs

- 3,143 counties, 1,864 of them with zero entries, plus a 1,279 county recheck queue.
- About 15,000 input tokens and 3,000 output tokens per county, which is 47.1M in and 9.4M out for
  discovery and 25.6M in and 2.6M out for the reality pass.
- 20 to 27 seconds per county on a local 9B at 16k context, so the whole country is roughly 17
  GPU hours of serial work. That number matters: the job is small by cluster standards.
- The 17 field schema is the real bar. A model that cannot fill it produces entries the validator
  throws away, which is what a 9B did on Avery County (9 written, 0 kept).

## Layer 1, free model endpoints that speak the OpenAI API

Counties per day is the minimum of the request, token and concurrency ceilings, at one 25 second
call per county. Where a provider does not publish a token per minute limit the figure is an
upper bound, not a promise.

| Provider | Counties/day | Binding limit | Notes | Source |
|---|---|---|---|---|
| bf16.ai trial | ~200 counties total | $0.20 credit | The rate is 180 RPM and 3 concurrent, but the free money is a one time $0.20 that expires in 30 days. A county costs about $0.001 at their $0.058 per M rate, so the trial covers roughly 200 counties; the remaining 2,900 cost about $3, and a $10 top up lifts the account to 600 RPM | bf16.ai pricing (verified) |
| Z.AI GLM-4.7-Flash | ~3,400 | one concurrent | Listed Free in all four price columns of the official table, not a promotion, about 1 req/s | docs.z.ai (verified) |
| Kilo AI Gateway | ~3,400 | 200/hour per IP | Works with no account at all | free-llm.com (tracker) |
| OVH AI Endpoints | ~2,900 | 2 RPM anonymous | 400 RPM with a key | free-llm.com (tracker) |
| Gemini free | ~1,000 | requests/day | 5 to 30 RPM and RPD by model, read AI Studio | ai.google.dev (verified process, numbers model-specific) |
| Groq free | ~1,000 | requests/day | 30 RPM, 1,000 RPD per model, numbers now only in the console | console.groq.com |
| ModelScope | ~250 | Magicubes | 200/day plus 50 for signing in, 0.5 to 2 cubes per call | free-llm.com (tracker) |
| VLM Run anonymous | ~100 | per IP | 10/min, 30/hr, 100/day, a free key lifts it | docs.vlm.run (verified) |
| Cerebras free trial | ~56 | 1M tokens/day | 5 RPM, while the $5 trial credit lasts | cerebras docs (verified) |
| Cloudflare 8B fp8 | ~60 | 10k neurons/day | A county costs about 166 neurons on the small model | CF docs plus arithmetic |
| Cloudflare 70B fp8 | ~10 | 10k neurons/day | About 1,014 neurons per county | CF docs plus arithmetic |
| AI Horde | ~200 | queue | Community GPUs, Gemma 4 E4B class, lowest priority anonymous | aihorde.net |

Confirmed dead or no longer free, so they should not appear in any plan: GitHub Models (retired
30 July 2026), Together, DeepInfra, SambaNova, Hugging Face Inference, Nebius, Ollama Cloud,
Mistral's Experiment tier (their price page now lists only chat plans), Lepton, Yi, AI21, and
Google Custom Search JSON (closing 1 January 2027, no new customers).

Run the lanes in parallel and the free stack is not 1,000 counties a day. Gemini at 1,000, Groq at
1,000, Z.AI Flash at about 3,400, ModelScope at 250, VLM Run at 100, Cerebras at 56 and Cloudflare
at 60 come to roughly 5,900 counties a day between them, which is the country in under a day,
assuming the models survive the validator.

Three of those corrections matter because I got them wrong before. Mistral free is gone, Cerebras is 5 RPM with a
1M token daily cap rather than 30 RPM, Cloudflare is worth about 60 counties a day on an 8B rather
than the hundreds a month I said, and bf16's 180 RPM is a rate, not an allowance.

## Layer 2, running the model yourself on free compute

| Option | What it gives | Reality for this job |
|---|---|---|
| Modal Starter | $30 of compute a month, no per token quota, up to 10 concurrent GPUs | T4 at $0.54/hr is 55 hours, A10 at $0.99/hr is 30 hours, L4 at $0.74/hr is 40 hours. At 20 s a county, 30 A10 hours is about 5,400 counties before overhead. This is the whole country in one month of free credit, on a model you choose, with your prompts never leaving the job |
| Modal research credits | Up to $10,000 for graduate students, labs and researchers, applied for on the pricing page | The no-sponsor version of Palmetto, and it runs whatever model you want rather than a 30B |
| NSF ACCESS | Explore and Discover allocations, fast turnaround, no proposal review | A graduate student can lead Explore under advisor guidance, and Jetstream2 is open to any US researcher or educator. The whole country is 17 GPU hours, so any allocation at all is sufficient. Still needs an advisor nod, so it is not friction-free |
| Kaggle | 30 GPU hours a week, T4 pair, 12 hour sessions | Fits a 14B or GPT-OSS-20B at 4 bit. Realistically 3,000 to 5,000 counties a week if sessions are driven well |
| Colab free | T4 with variable session caps | Fine for a test, unreliable for an unattended queue |
| Oracle Always Free | 2 OCPU and 12 GB ARM (cut from 4 and 24), 200 GB block, 24/7 | Not an inference box. Ideal as the always-on host for a self-hosted search instance and the nightly fetcher |
| GitHub Actions, public repo | No minute cap, 6 hours per job, many concurrent jobs | The cheapest fetch farm on the list. `fetch_evidence.py` needs no GPU, so 20 parallel jobs can build packets for the queue while the model lane lags behind |

## Layer 3, where the evidence comes from, which is the actual bottleneck

| Source | Status | Notes |
|---|---|---|
| Tavily | Free, 1,000 credits a month, no card | Verified in their docs. About 100 counties a month at 8 to 10 searches each |
| Brave Search API | Free tier exists but wants a card | 1,000 requests a month after the $5 credit |
| Google Custom Search JSON | Dying | Closes 1 January 2027, new customers refused. Do not build on it |
| DuckDuckGo HTML, Mojeek | Blocked from this machine | 200 OK with zero result links, and Mojeek served an abort page |
| Public SearXNG instances | Unusable from here | Six tried, one returned 429, one timed out, three returned zero results |
| Self-hosted SearXNG | The keyless answer | Runs in a container on the free Oracle VM or the laptop, exposes the JSON API, aggregates several engines. Upstream engines still rate limit, so it is a throughput fix, not infinite |
| OpenStreetMap Overpass | Works, keyless | 59 named places in Avery County against 3 published, but only 4 websites and 2 Wikipedia articles. It is a completeness index, not evidence. Rotate endpoints, expect 502s |
| Jina Reader | Free without a key, per IP limits | Turns any URL into clean text, including pages that block a plain fetch |
| Wikipedia and Wikidata | Free, SPARQL | Elevation, area, founding dates, coordinates. Much of the 17 field schema can be grounded here before the model writes a word |
| Common Crawl | Free | Bulk HTML if a county's sites need reconstructing offline |

## Palmetto against all of that

Palmetto's gateway serves gemma-4-31b, qwen3-30b-a3b-instruct-fp8, gptoss-20b and an embedding
model, behind an on-campus or VPN requirement, and a faculty sponsor for a student.

- Z.AI serves GLM-4.7-Flash for nothing, with no sponsor and no VPN, and Gemini's free lane is
  1,000 counties a day.
- Modal's $30 monthly credit runs any model you like, and 30 A10 hours is about 5,400 counties.
- ACCESS is the legitimate research route and needs an advisor rather than a sponsor, and gives
  far more compute than this job needs.
- Nothing in the pipeline needs a cluster. It needs about 17 GPU hours and 3,143 evidence packets.

Palmetto is therefore the worst option on cost, on friction and on model quality. It only wins on
concurrency, and concurrency was never the constraint.

## The recommendation

1. Create a Z.AI key and a Gemini key today, both no card. GLM-4.7-Flash is genuinely $0 and
   Gemini's flash allowance is 1,000 requests a day, so those two lanes alone are about 4,400
   counties a day, which is the country in a day and a half.
2. Run `cluster/bakeoff.py` on Fairfield, Avery and one dense county across the four lanes that
   matter (Z.AI Flash, Gemini, Groq, Cerebras) and keep the pair with the best recall per county of
   quota. Backfill with the rest rather than trusting any one of them.
3. If a lane's quality collapses or the quotas bite, $10 at bf16 covers the rest of the country at
   600 RPM and $30 of Modal credit covers it on a model of your own. Neither needs a sponsor.
4. Create the Tavily key for evidence now, and stand up self-hosted SearXNG on the free Oracle ARM
   VM when the 1,000 monthly credits become the limit, which they will around county 120.
5. If any provider refuses or degrades, `modal run` the same worker with the same prompt, or push
   the fetcher to GitHub Actions on a public repo. Both are already compatible because the worker
   only takes `--base-url` and `--model`.
6. Keep local Ollama for the merge, which is where you wanted no data leaving the machine.

## What is verified and what is not

Verified from the vendor's own documentation: Z.AI's free Flash models, bf16's trial credit and rate
table, VLM Run anonymous limits,
Cloudflare neuron budget and per model prices, Cerebras tier structure, Tavily's free allowance,
Modal's GPU prices and the $30 Starter credit, the ACCESS eligibility rules, Oracle's cut free
tier, GitHub Actions limits, and the GitHub Models retirement.

Reported by the free-llm.com tracker and not yet confirmed in a console: Z.AI's one concurrent
limit, Kilo's 200/hour with no account, OVH's 2 and 400 RPM, ModelScope's Magicube accounting, Groq's current per
model free numbers, and Lightning AI's free hours.

Not established at all: whether bf16 or Z.AI train on prompts. Their terms have to be read before
the discovery run, the same way Palmetto's were.
