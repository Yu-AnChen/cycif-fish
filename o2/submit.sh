#!/bin/bash
# Run a project on HMS O2: one array task per sample (all its segmenters).
#   1) spot detection on a GPU node
#   2) everything else on CPU nodes, after (1) finishes
# Steps that are already up to date are skipped, so re-submitting is safe.
#
# usage: o2/submit.sh project.toml [SAMPLE1 SAMPLE2 ...]   (default: all samples in the file / sample sheet)
# resources: override with e.g. GPU_TIME=0-12:00 CPU_MEM=48G o2/submit.sh ...
# memory: measured peak ~12 GB (fish step) for a 36k x 61k px slide; scales with pixel count
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
PROJECT=$(realpath "$1"); shift
cd "$REPO"

if [ $# -gt 0 ]; then
    SLIDES=("$@")
else
    # unique sample names: spots are per sample, so one GPU task per sample
    mapfile -t SLIDES < <(pixi run -q python -c "import sys; from cycif_fish import cli; print(*dict.fromkeys(s['name'] for s in cli.load(cli.parser().parse_args(['status', sys.argv[1]]))), sep='\n')" "$PROJECT")
fi
N=${#SLIDES[@]}
[ "$N" -gt 0 ] || { echo "no samples in $PROJECT" >&2; exit 1; }
LOGS="$(dirname "$PROJECT")/logs"
mkdir -p "$LOGS"
echo "$N samples: ${SLIDES[*]}"

J1=$(sbatch --parsable -J fish-spots --array=0-$((N - 1)) \
    -p "${GPU_PARTITION:-gpu}" --gres=gpu:1 -c 4 --mem="${GPU_MEM:-16G}" -t "${GPU_TIME:-0-08:00}" \
    -o "$LOGS/%x-%A_%a.log" \
    o2/job.sh "$PROJECT" "${SLIDES[*]}" spots)

J2=$(sbatch --parsable -J fish-tables --array=0-$((N - 1)) --dependency=afterany:"$J1" \
    -p "${CPU_PARTITION:-short}" -c 4 --mem="${CPU_MEM:-24G}" -t "${CPU_TIME:-0-02:00}" \
    -o "$LOGS/%x-%A_%a.log" \
    o2/job.sh "$PROJECT" "${SLIDES[*]}" qc fish render)

echo "submitted: spots $J1 (gpu), rest $J2 (cpu, after $J1); logs in $LOGS"
echo "check:     cd $REPO && pixi run cycif-fish status $PROJECT"
