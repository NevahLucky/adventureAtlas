#!/bin/bash
#SBATCH --job-name=atlas
#SBATCH --array=1-10%4
#SBATCH --cpus-per-task=2
#SBATCH --mem=4G
#SBATCH --time=04:00:00
#SBATCH --output=cluster/logs/atlas-%A_%a.out
#SBATCH --error=cluster/logs/atlas-%A_%a.err
#SBATCH --partition=work1
# #SBATCH --account=YOUR_ALLOCATION
#
# One array task = one county. The task index picks a line from a queue file:
#
#   sbatch --array=1-400%24 cluster/atlas_job.sbatch                       # discovery + recheck
#   ATLAS_QUEUE=cluster/queue_reality.txt sbatch --array=1-200%12 cluster/atlas_job.sbatch
#
# Check the partition name and your account first with:  sinfo -s  and  sacctmgr show assoc user=$USER
# Nothing here needs a GPU. The model runs on Clemson's own inference service, so the job is
# network-bound and light: two cores and a few GB is generous.
#
# Environment (set once, in ~/.atlas.env, never in the repo):
#   RCD_LLM_API_KEY=...        API key from llm.rcd.clemson.edu (and a ColdFront allocation)
#   ATLAS_MODEL=gemma-4-31b    exact id from https://llm.rcd.clemson.edu/ui/models
#   ATLAS_API_BASE=https://llm.rcd.clemson.edu/v1
#   TAVILY_API_KEY=...         optional, only if this job is allowed to fetch pages too

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:?run this with sbatch from the repo root}"
[ -f "$HOME/.atlas.env" ] && set -a && . "$HOME/.atlas.env" && set +a

mkdir -p cluster/logs data/evidence data/regions

QUEUE=${ATLAS_QUEUE:-cluster/queue.txt}
LINE=$(sed -n "${SLURM_ARRAY_TASK_ID}p" "$QUEUE")
[ -z "$LINE" ] && { echo "no queue line for task ${SLURM_ARRAY_TASK_ID}"; exit 0; }

IFS='|' read -r MODE STATE COUNTY HAVE FLOOR <<< "$LINE"
SLUG=$(printf '%s-%s' "$STATE" "$COUNTY" | tr '[:upper:] ' '[:lower:]-' | tr -cd 'a-z0-9-')

PACKET="data/evidence/${SLUG}.json"
[ "$MODE" != "discover" ] && PACKET="data/evidence/${SLUG}-${MODE}.json"

echo "task ${SLURM_ARRAY_TASK_ID}: $MODE $COUNTY, $STATE  (${HAVE}/${FLOOR})  queue $QUEUE  node $(hostname)"

# Fetch only if this node can reach the open web. If it cannot, the packet must already exist
# (built at home and rsynced up). A missing packet is a clean skip, not a crash.
if [ ! -s "$PACKET" ] && [ -n "${TAVILY_API_KEY:-}" ]; then
  python3 cluster/fetch_evidence.py --state "$STATE" --county "$COUNTY" --mode "$MODE" || true
fi
if [ ! -s "$PACKET" ]; then
  echo "SKIP: no evidence packet at $PACKET (fetch it where there is egress)"
  exit 0
fi

python3 cluster/atlas_research.py --packet "$PACKET" --mode "$MODE" \
  ${ATLAS_MODEL:+--model "$ATLAS_MODEL"} ${ATLAS_API_BASE:+--base-url "$ATLAS_API_BASE"}
