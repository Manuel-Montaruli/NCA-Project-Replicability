#!/usr/bin/env bash
# Launch one combo run on the server. Run it in the tmux `claude` pane, where the keys are exported:
#   bash ~/NCA/NCA-RAG-for-SWE-Agent/analysis/run_combo.sh <chunker>__<retriever> [suffix]
# It never prints the keys; it only checks that they are set.
set -uo pipefail

COMBO="${1:?usage: run_combo.sh <chunker>__<retriever> [suffix]}"
SUFFIX="${2:-}"
: "${HF_TOKEN:?HF_TOKEN is not set in this shell}"
: "${ONEPROVIDER_API_KEY:?ONEPROVIDER_API_KEY is not set in this shell}"

RAG="$HOME/NCA/NCA-RAG-for-SWE-Agent"
SWE="$HOME/NCA/SWE-agent"
NAME="qwen-3-8-flash-oneprovider-doc-test-3__${COMBO}${SUFFIX:+__${SUFFIX}}"
OUT="trajectories/${NAME}"

fail() { echo "run_combo: $*" >&2; exit 1; }

branch="$(git -C "$RAG" branch --show-current)"
[ "$branch" = "combo/${COMBO}" ] || fail "RAG repo is on '${branch}', expected combo/${COMBO}"
[ -z "$(git -C "$RAG" status --porcelain --untracked-files=no)" ] || fail "RAG repo has tracked changes"
active="$(cd "$RAG" && python3 src/combo.py --name)"
[ "$active" = "$COMBO" ] || fail "src/combo.py says '${active}', expected ${COMBO}"
[ ! -e "$SWE/$OUT" ] || fail "$SWE/$OUT already exists (use a suffix such as r2)"

rm -rf "$RAG/output"

cd "$SWE" || fail "cannot cd to $SWE"
# shellcheck disable=SC1091
source .venv/bin/activate
mkdir -p "$OUT"
{
  echo "combo=${COMBO}"
  echo "suffix=${SUFFIX}"
  echo "branch=${branch}"
  echo "commit=$(git -C "$RAG" rev-parse HEAD)"
  echo "config=./config/models/qwen-3-8-flash/oneprovider/doc_config.yaml"
  echo "start=$(date -Is)"
} > "$OUT/combo_meta.txt"

sweagent run-batch \
  --config ./config/models/qwen-3-8-flash/oneprovider/doc_config.yaml \
  --instances.type swe_bench \
  --instances.subset verified \
  --instances.split test \
  --instances.slice :3 \
  --num_workers 3 \
  --output_dir "$OUT" 2>&1 | tee "$OUT/console.log"
status=$?

{
  echo "end=$(date -Is)"
  echo "exit_code=${status}"
} >> "$OUT/combo_meta.txt"
echo "run_combo: finished ${NAME} (exit ${status})"
