# cycif-fish

FISH spot counts per cell for CyCIF + FISH slides. Inputs:

* an image with the FISH channels, registered to the masks (e.g. cycle-2 of a 2-cycle slide)
* one or two label masks: nucleus and/or cell, usually mccellpose from mcmicro 2.0
* optional: an existing quantification table (e.g. mcmicro's MCQUANT csv), csv or parquet

Standard quantification (mean intensities) is **not** done here; that is
mcmicro's job. This tool adds FISH spots to it.

## Outputs

**FISH table**, `<slide>-fish.csv`: one row per object (every label in the masks),
indexed by `CellID`. For each probe:

| column | |
|---|---|
| `count_<probe>` | number of spots whose peak pixel is in the object |
| `sum_peak_int_<probe>` | sum of the raw FISH intensity at those peak pixels |

With both masks the columns come twice, `…_nuc` and `…_cell`; the masks must
share IDs, as mccellpose's do. With one mask there is no suffix.
`X_centroid`/`Y_centroid` of each mask are included (suffixed the same way).

**Merged table**, `<slide>-merged.csv`: only made when `quant` is set. It is
the quantification table(s) with the FISH columns joined on `CellID`. Before
joining it checks that each table was made with these masks: every CellID must
exist in the mask(s), and at least 95% of the table's centroids must lie within
3 px of one mask's (nucleus or cell, so a table from either passes). If a check
fails the step fails, so cells are never silently mismatched. Several tables
must have the same CellIDs.

`table_format = "parquet"` writes parquet instead of csv. Input tables can be
either; the format is taken from the extension.

## Steps

| step | input | what it does | output in |
|---|---|---|---|
| `spots` | FISH image | Spotiflow spot detection (GPU, ~30 min/slide) | `<out>/<slide>/spots/` |
| `qc` | FISH image + spots | spot QC image: DNA, FISH channels, spots (`<probe>_spots_p<threshold>`) | `<out>/<slide>/spots/` |
| `fish` | spots + masks | the FISH table + count histograms | `<out>/<slide>/<seg_tag>/` |
| `render` | spot QC image + masks + FISH table | QC image: outlines colored by count (value = count + 1) | `<out>/<slide>/<seg_tag>/` |
| `merge` | FISH table + `quant` | the merged table; `off` when `quant` is not set | `<out>/<slide>/<seg_tag>/` |

Spot detection does not depend on the masks, so it runs once per slide and is
reused for every segmentation version. Only `spots` needs the GPU; `dna_channel`
only affects `qc`.

**What made a result**: the spot settings (model, threshold, channels, Spotiflow
version, image) are stored inside each spot table, and in the FISH and merged
tables (with the masks and quantification tables used) when they are parquet:
`cycif_fish.counts.read_meta(path)`. `spots/<slide>-spots-params.json` has the same
for reading by eye.

## How runs work: run any time, again and again

`cycif-fish run` looks at every slide and step and:

* **skips** steps that are done,
* **waits** on steps whose inputs don't exist yet (no FISH image yet, masks
  not made yet), and runs what it can,
* **re-runs** steps whose inputs changed (a mask or table was replaced, a
  threshold changed), and everything downstream of them.

So just run it again whenever something new arrives. What a step was made
from is recorded by file name, size and time, not full path, so the same output
folder can be used from Windows (`//server/share/...`) and from O2 (`/n/files/...`).
`cycif-fish status` (or the GUI) shows `done / stale / ready / waiting / off` for every slide and step,
and says what each waiting step is missing.

### Updating the segmentation

* **New segmentation version** (new method, new parameters): point the masks
  and `quant` at the new files and set a new `seg_tag`. Results go to
  `<out>/<slide>/<new tag>/` next to the old ones; spots are reused.
* **Files overwritten in place**, e.g. mcmicro re-run into the same folder: same
  tag, just run again. The changed files are detected and everything that used
  them is redone.

## Install (once)

1. Install pixi: https://pixi.sh. On Windows, in PowerShell:
   `iwr -useb https://pixi.sh/install.ps1 | iex`. On O2:
   `curl -fsSL https://pixi.sh/install.sh | bash`.
2. `git clone https://github.com/Yu-AnChen/cycif-fish`, `cd cycif-fish`, `pixi install`.
   This installs Python, Spotiflow, torch with CUDA, and Qt, about 6 GB.

## Use

### GUI (Windows)

Double-click `gui.cmd` (or `pixi run gui`). Open or create a project file, fill
in the paths, list the slides, then press **Check status** and **Run**. The log
streams in the window. Paths are kept as typed; relative ones are relative to
the project file's folder (shown under the form), and **Save as…** to another
folder adjusts them. **Run** saves the file first only if something was edited;
saving drops comments in the file.

### Command line

```
pixi run cycif-fish status project.toml
pixi run cycif-fish run    project.toml
pixi run cycif-fish run    project.toml --slides SLIDE3 --steps spots
```

To run from outside the repo, add `--manifest-path C:/path/to/cycif-fish/pyproject.toml`
after `pixi run`.

**No project file needed for a single slide**: every setting is also a flag.

```
pixi run cycif-fish run --slides SLIDE3 --out D:/out ^
    --fish-image D:/SLIDE3-cycle-2.ome.tif ^
    --nucleus-mask D:/seg/SLIDE3_nucleus_mask.ome.tif --cell-mask D:/seg/SLIDE3_mask.ome.tif ^
    --quant D:/quant/SLIDE3_SLIDE3_mask.csv
```

With a project file, flags override it, including its `[overrides.<slide>]`.
`cycif-fish run --help` lists every setting.

**Counting only**, from spot tables that already exist (e.g. detected on another
machine) and a mask; no project file, nothing skipped:

```
pixi run cycif-fish count D:/out/SLIDE3/spots/SLIDE3-spots-*.parquet ^
    --cell-mask D:/seg/SLIDE3_mask.ome.tif --quant D:/quant/SLIDE3_SLIDE3_mask.csv ^
    -o D:/counts/SLIDE3-fish.csv
```

Probe names come from the spot tables. With `--quant` it also writes
`SLIDE3-fish-merged.csv`, with the same checks as the `merge` step.

**Trying other settings**: use a separate output folder, e.g.
`--out D:/fish-test --prob-thresh default 0.5 0.4`. Spots are shared by every
segmentation version in one output folder, so changing a spot setting there
replaces them and makes all their results out of date.

### HMS O2

Use Linux paths in the project file, then:

```
o2/submit.sh /n/scratch/users/x/xx123/fish/project.toml
```

This submits a GPU array job for `spots` and, after it, a CPU array job for the
other steps; one task per slide. Logs go to `logs/` next to the project file.
Resources can be changed with environment variables, e.g.
`GPU_TIME=0-12:00 CPU_MEM=96G o2/submit.sh …`. Re-submitting only redoes what is
not done.

## Project file

See `examples/mcmicro2-mccellpose.toml` (template) and `examples/two-cycle-fish.toml`
(a 2-cycle CyCIF + FISH study). Path values can use `{name}` for the slide name and `*` as a
wildcard; a wildcard must match exactly one file, and if it matches none (or
several) the slide waits. Relative paths are relative to the project file. `[overrides.<slide>]` changes settings for one slide.

| key | default | |
|---|---|---|
| `out` | | output folder |
| `fish_image` | | image with the FISH channels, same pixel grid as the masks |
| `nucleus_mask`, `cell_mask` | | label masks; one or both (both: same IDs) |
| `seg_tag` | `mccellpose` | name of the segmentation version |
| `quant` | none | existing quantification table(s), csv/parquet, made with these masks; several are joined on CellID (repeated marker names get `_2`, …) |
| `table_format` | `csv` | `csv` or `parquet` |
| `dna_channel` | `0` | DNA channel in the FISH image (QC image only) |
| `spot_channels` | `[2, 3, 5]` | FISH channels, **0-based** |
| `spot_names` | `["CEP12", "MDM2", "CDK4"]` | |
| `prob_thresh` | `["default", 0.4, 0.4]` | Spotiflow threshold per channel; lower = more spots |
| `model` | `hybiss` | Spotiflow pretrained model |

In the GUI, separate several `quant` files with `;`.

## Needs

* NVIDIA GPU for `spots` (8 GB is enough). CPU works but is very slow.
* RAM: about 16 GB for a full TMA slide (a mask is loaded whole); 32 GB is comfortable.
* Disk: about 13 GB of output per slide, almost all of it the two QC images.

## Provenance

The steps come from an earlier in-house FISH analysis (mcmicro-FISH, then
standalone scripts). They use the same Spotiflow version, model, thresholds and
assignment rules; validated against those outputs on a full slide.
