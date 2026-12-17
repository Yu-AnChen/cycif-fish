# cycif-fish

Python package in `src/cycif_fish/`, environment in `pyproject.toml` (pixi; win-64 + linux-64).
Run things with `pixi run cycif-fish ...` from the repo root.

Scope: FISH spots -> per-object FISH table (+ optional merge with an existing
quantification table). Standard mean-intensity quantification is mcmicro's job, not this tool's.

- `config.py`: `KEYS` is the single list of settings. It drives the CLI flags, the GUI form and `init`; add a setting there.
- `pipeline.py`: the steps (`plan`), output layout (`layout`) and change detection (`.stamps/<step>.json` = input size/mtime + settings).
  A step waits until user inputs exist and the upstream steps it uses are `done`. `merge` is `off` without `quant`.
- `spots.py`, `counts.py` (FISH table, merge + mask-consistency checks), `render.py`: the image processing.
  Changing their output changes results. Validate on a full slide (real project file kept outside the repo) before committing.
- `gui.py`: PySide6 front end. It writes the project file and runs `python -m cycif_fish run` in a QProcess.
- `o2/`: SLURM scripts for HMS O2.

Data are large (whole-slide OME-TIFF, tens of GB). Never load a full image to test; use `status` to check config changes.
