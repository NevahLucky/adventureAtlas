#!/bin/bash
# What this cluster can actually do for the atlas. Run it on a COMPUTE node, not a login node:
#
#   salloc --time=00:10:00 --cpus-per-task=1 --mem=2G
#   bash cluster/probe.sh
#
# It answers four questions in order, and the answers decide the architecture:
#   1. Is there a sanctioned model endpoint, and is it reachable from here?
#   2. Do compute nodes have general internet egress (scraping) or only the Clemson network?
#   3. Is Ollama or a container runtime available at all, in case you want self-hosted inference?
#   4. Where can output live and how big is it?

set -u
say() { printf '\n=== %s\n' "$*"; }

say "node"
hostname
whoami
date
python3 --version 2>&1
echo "SLURM_JOB_ID=${SLURM_JOB_ID:-none}  PARTITION=${SLURM_JOB_PARTITION:-none}"

say "partitions and limits"
sinfo -s 2>&1 | head -20
command -v sacctmgr >/dev/null && sacctmgr -n show assoc user="$USER" format=account,partition%40,qos%30 2>&1 | head -20

say "sanctioned model endpoint (llm.rcd.clemson.edu)"
if [ -n "${RCD_LLM_API_KEY:-}" ]; then
  curl -sS -m 20 -o /tmp/models.json -w 'HTTP %{http_code} in %{time_total}s\n' \
    https://llm.rcd.clemson.edu/v1/models -H "Authorization: Bearer $RCD_LLM_API_KEY" \
    && python3 -c "import json;d=json.load(open('/tmp/models.json'));print(len(d.get('data',[])),'models:',', '.join(m['id'] for m in d.get('data',[])[:12]))" 2>&1
else
  echo "RCD_LLM_API_KEY not set; checking reachability only"
  curl -sS -m 20 -o /dev/null -w 'HTTP %{http_code} in %{time_total}s\n' https://llm.rcd.clemson.edu/v1/models 2>&1
fi

say "general internet egress"
for u in https://en.wikipedia.org https://www.tripadvisor.com https://duckduckgo.com; do
  printf '%-32s ' "$u"
  curl -sS -m 15 -o /dev/null -w 'HTTP %{http_code} %{time_total}s\n' "$u" 2>&1 || echo unreachable
done

say "ollama / containers"
command -v ollama >/dev/null && { which ollama; ollama --version; ollama list | head; } || echo "no ollama on PATH"
command -v apptainer >/dev/null && apptainer --version || echo "no apptainer"
command -v singularity >/dev/null && singularity --version || echo "no singularity"
module spider ollama 2>&1 | head -8
module avail 2>&1 | grep -iE 'ollama|llama|cuda|conda' | head -10

say "storage"
echo "HOME=$HOME"
df -h "$HOME" 2>&1 | tail -1
[ -d /scratch ] && df -h /scratch 2>&1 | tail -1 || echo "/scratch not mounted"
quota -s 2>&1 | head -5 || true
ls -ld /project 2>/dev/null || true

say "verdict"
echo "Feed the numbers above into cluster/README.md. The only one that changes the design is"
echo "general internet egress: with it, one job fetches and researches; without it, fetch at"
echo "home (or on a login node, politely) and rsync packets to data/evidence/ before submitting."
