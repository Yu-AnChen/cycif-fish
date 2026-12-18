# cycif-fish

Python package in `src/cycif_fish/`, environment in `pyproject.toml` (pixi; win-64 + linux-64).
Run things with `pixi run cycif-fish ...` from the repo root.

Scope: FISH spots -> per-object FISH table (+ optional merge with an existing
quantification table). Standard mean-intensity quantification is mcmicro's job, not this tool's.

- `config.py`: `KEYS` is the single list of settings. It drives the CLI flags and the GUI form; add a setting there.
- `pipeline.py`: the steps (`plan`), output layout (`layout`) and change detection (`.stamps/<step>.json` = input
  name/size/mtime, output names, settings; taken before the step runs; names not full paths, so Windows and O2 agree).
  A step waits until user inputs exist and the upstream steps it uses are `done`. `merge` is `off` without `quant`.
- `spots.py` (`spots` = GPU detection only, `qc` = spot QC image), `counts.py` (FISH table, merge + mask-consistency
  checks, parquet metadata via `write_table`/`read_meta`), `render.py`: the image processing.
  Changing their output changes results. Validate on a full slide (real project file kept outside the repo) before committing.
- `cli.py`: `run` / `status` / `gui`, plus `count` (FISH table straight from spot tables + masks, no stamps).
- `gui.py`: PySide6 front end. It saves the project file only after edits (paths kept as written) and runs
  `python -m cycif_fish run` in a QProcess.
- `o2/`: SLURM scripts for HMS O2.

Data are large (whole-slide OME-TIFF, tens of GB). Never load a full image to test; use `status` to check config changes.
