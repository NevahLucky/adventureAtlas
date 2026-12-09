# Getting the keys

Nine names are already stubbed in `~/.atlas.env` with empty values and mode 600. Fill in the four
that matter, in this order, and the pipeline has a free lane for discovery, a second lane for the
review pass and a search key for evidence.

Rules that apply to all of them: never paste a secret into a chat window, never pass one on a
command line where it lands in shell history or `ps`, and read them only from the env file.

    set -a; . ~/.atlas.env; set +a

## 1. Z.AI, GLM-4.7-Flash, free

1. Open https://z.ai/manage-apikey/apikey-list and sign up with an email address. No card.
2. The page lists API keys. Create one and copy it once, it is not shown again.
3. Put it in `~/.atlas.env` as `ZAI_API_KEY=...`.

Base URL is `https://api.z.ai/api/paas/v4`, model `glm-4.7-flash`. Only the Flash models are free
(`glm-4.7-flash`, `glm-4.5-flash`, `glm-4.6v-flash` for images); everything else is either paid or
on a limited time promotion. The China platform at `open.bigmodel.cn` has separate accounts, so do
not mix them.

Test it:

    curl -s https://api.z.ai/api/paas/v4/chat/completions \
      -H "Authorization: Bearer $ZAI_API_KEY" -H "Content-Type: application/json" \
      -d '{"model":"glm-4.7-flash","messages":[{"role":"user","content":"say ok"}]}'

## 2. Google AI Studio, Gemini free tier

1. Open https://aistudio.google.com/apikey and sign in with a Google account.
2. Create API key, let it make a new project if it offers, copy the key.
3. `GEMINI_API_KEY=...` in `~/.atlas.env`.

No billing account is needed for the free tier. Limits are per project and per model, and the
current numbers live in AI Studio under rate limits rather than in the docs.

Test it:

    curl -s "https://generativelanguage.googleapis.com/v1beta/models" \
      -H "x-goog-api-key: $GEMINI_API_KEY" | head -c 300

## 3. Tavily, evidence collection

1. Open https://app.tavily.com/home and sign in with Google or GitHub.
2. The dashboard lists API keys. Create a Development key, which allows 100 requests a minute.
3. `TAVILY_API_KEY=...` in `~/.atlas.env`.

Every account starts with 1,000 free credits a month and no card. That is about 100 counties at
8 to 10 searches each, so it is the first quota you will hit.

Test it:

    curl -s https://api.tavily.com/search -H "Authorization: Bearer $TAVILY_API_KEY" \
      -H "Content-Type: application/json" -d '{"query":"Avery County NC attractions","max_results":3}'

## 4. Optional second lanes

Groq at https://console.groq.com/keys, free tier 30 requests a minute and 1,000 a day per model,
`GROQ_API_KEY`. Cerebras at https://cloud.cerebras.ai, `CEREBRAS_API_KEY`, 5 RPM and 1M tokens a
day while the trial credit lasts. Cloudflare Workers AI needs an account id plus an API token from
https://dash.cloudflare.com/profile/api-tokens, `CLOUDFLARE_ACCOUNT_ID` and
`CLOUDFLARE_API_TOKEN`, and buys about 60 counties a day on an 8B.

bf16 at https://bf16.ai/auth/register, `BF16_API_KEY`, is not a free lane despite the 180 RPM: the
free money is a one time $0.20 trial, and a $10 top-up buys the rest of the country at 600 RPM.

## Running a bakeoff with whichever keys exist

    cd ~/Isolate/adventures-atlas
    python3 cluster/bakeoff.py --env-file ~/.atlas.env \
      --packets 'data/evidence/*-recheck.json'

Providers whose key is missing print `skipped` and the rest are scored against the entries the
atlas already publishes. `cluster/providers.json` already lists `zai-glm47flash`, `gemini-flash`,
`groq-gptoss120b` and `bf16-deepseek`, so nothing needs editing to add a lane.

## The first thing to check on each new lane

Whether it fills all 17 fields. A 9B on the Avery packet wrote nine entries and the validator kept
none, because it left start, rating, company, party, customer, unique and buzz blank. If a free
model does the same, its throughput number is worthless and the lane should be dropped.
