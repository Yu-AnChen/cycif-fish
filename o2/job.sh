#!/bin/bash
# One SLURM array task = one sample. Called by o2/submit.sh.
# args: project.toml "SLIDE1 SLIDE2 ..." step [step ...]
set -euo pipefail
PROJECT=$1
read -r -a SLIDES <<< "$2"
shift 2
NAME=${SLIDES[$SLURM_ARRAY_TASK_ID]}
cd "$SLURM_SUBMIT_DIR"
echo "$(date) $NAME on $(hostname): $*"
PYTHONUNBUFFERED=1 pixi run cycif-fish run "$PROJECT" --samples "$NAME" --steps "$@"
