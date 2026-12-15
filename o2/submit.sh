#!/bin/bash
# Run a project on HMS O2: one array task per slide.
#   1) spot detection on a GPU node
#   2) everything else on CPU nodes, after (1) finishes
# Steps that are already up to date are skipped, so re-submitting is safe.
#
# usage: o2/submit.sh project.toml [LSP00001 LSP00002 ...]   (default: all slides in the file)
# resources: override with e.g. GPU_TIME=0-12:00 CPU_MEM=128G o2/submit.sh ...
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
PROJECT=$(realpath "$1"); shift
cd "$REPO"

if [ $# -gt 0 ]; then
    SLIDES=("$@")
else
    mapfile -t SLIDES < <(pixi run -q python -c "import sys, tomli; print(*tomli.load(open(sys.argv[1], 'rb'))['slides'], sep='\n')" "$PROJECT")
fi
N=${#SLIDES[@]}
LOGS="$(dirname "$PROJECT")/logs"
mkdir -p "$LOGS"
echo "$N slides: ${SLIDES[*]}"

J1=$(sbatch --parsable -J fish-spots --array=0-$((N - 1)) \
    -p "${GPU_PARTITION:-gpu}" --gres=gpu:1 -c 4 --mem="${GPU_MEM:-64G}" -t "${GPU_TIME:-0-08:00}" \
    -o "$LOGS/%x-%A_%a.log" \
    o2/job.sh "$PROJECT" "${SLIDES[*]}" spots)

J2=$(sbatch --parsable -J fish-quant --array=0-$((N - 1)) --dependency=afterany:"$J1" \
    -p "${CPU_PARTITION:-short}" -c 4 --mem="${CPU_MEM:-96G}" -t "${CPU_TIME:-0-12:00}" \
    -o "$LOGS/%x-%A_%a.log" \
    o2/job.sh "$PROJECT" "${SLIDES[*]}" quant1 quant2 counts render merge)

echo "submitted: spots $J1 (gpu), rest $J2 (cpu, after $J1); logs in $LOGS"
echo "check:     cd $REPO && pixi run cycif-fish status $PROJECT"
