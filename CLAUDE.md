# cycif-fish

Python package in `src/cycif_fish/`, environment in `pyproject.toml` (pixi; win-64 + linux-64).
Run things with `pixi run cycif-fish ...` from the repo root.

Scope: FISH spots -> one per-object FISH table per mask, like MCQUANT's one table per mask. Input is mcmicro's
`samplesheet_segmented.csv` (sample, registered_image, mask, segmenter; optional fish_image) or path patterns.
Standard quantification and joining with it are not this tool's job.

- `config.py`: `KEYS` is the single list of settings. It drives the CLI flags and the GUI form; add a setting there.
  `jobs()` gives one resolved settings dict per (sample, segmenter); spots are per sample, shared by its segmenters.
- `pipeline.py`: the steps (`plan`), output layout (`layout`) and change detection (`.stamps/<step>.json` = input
  name/size/mtime, output names, settings; taken before the step runs; names not full paths, so Windows and O2 agree).
  A step waits until user inputs exist and the upstream steps it uses are `done`. `write_sheet` writes
  `<out>/samplesheet_fish.csv` after each run.
- `spots.py` (`spots` = GPU detection only, `qc` = spot QC image), `counts.py` (FISH table, parquet metadata via
  `write_table`/`read_meta`), `render.py`: the image processing.
  Changing their output changes results. Validate on a full slide (real project file kept outside the public repo) before committing.
  Never commit internal paths or sample IDs: the repo is public.
- `cli.py`: `run` / `status` / `gui`, plus `count` (FISH tables straight from spot tables + masks, no stamps).
- `gui.py`: PySide6 front end. It saves the project file only after edits (paths kept as written) and runs
  `python -m cycif_fish run` in a QProcess.
- `o2/`: SLURM scripts for HMS O2.

Data are large (whole-slide OME-TIFF, tens of GB). Never load a full image to test; use `status` to check config changes.

The README's Settings block is `examples/mcmicro2-mccellpose.toml` verbatim: change both together.
Releases: tag `vYYYY.M.N` (CalVer, as in palom; N counts releases in the month from 1); setuptools-scm reads it.
