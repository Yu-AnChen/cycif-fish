# cycif-fish

FISH spot counts per cell for CyCIF + FISH slides. Inputs:

* an image with the FISH channels, registered to the masks (e.g. cycle-2 of a 2-cycle slide)
* one or more label masks, usually mccellpose's cell and nucleus masks from mcmicro 2.0

It takes the same sample sheet mcmicro writes after segmentation, and writes one
FISH table per mask, like MCQUANT writes one quantification table per mask.
Standard quantification (mean intensities) is **not** done here; that is
mcmicro's job.

## Sample sheet

mcmicro writes `<outdir>/segmentation/samplesheet_segmented.csv`, one row per mask:

```csv
sample,registered_image,mask,segmenter
SAMPLE1,D:/mcmicro/registration/ashlar/SAMPLE1.ome.tif,D:/mcmicro/segmentation/mccellpose/SAMPLE1_mask.ome.tif,mccellpose
SAMPLE1,D:/mcmicro/registration/ashlar/SAMPLE1.ome.tif,D:/mcmicro/segmentation/mccellpose/SAMPLE1_nucleus_mask.ome.tif,mccellpose
```

Use it as is when the FISH channels are in `registered_image`. When they are in
another image, e.g. the FISH cycle of a 2-cycle slide, copy the sheet, add a
**`fish_image`** column and fill it in; `registered_image` is then kept for the
record only. See `examples/samplesheet.csv`. Edit it in Excel if you like
(save as CSV).

* Several segmenters for one sample (rows with different `segmenter`) give
  results side by side; spots are detected once per sample.
* The image(s) must be the same for every row of a sample.
* Relative paths are relative to the sheet's folder.

## Outputs

**FISH table**, `<out>/<sample>/<segmenter>/<mask name>_fish.csv`, one per mask
(e.g. `SAMPLE1_mask_fish.csv`, `SAMPLE1_nucleus_mask_fish.csv`): one row per
object (every label in the mask), indexed by `CellID`. For each probe:

| column | |
|---|---|
| `count_<probe>` | number of spots whose peak pixel is in the object |
| `sum_peak_int_<probe>` | sum of the raw FISH intensity at those peak pixels |

plus `X_centroid`/`Y_centroid`, to check a join with MCQUANT's table of the same
mask. `table_format = "parquet"` writes parquet instead.

**`<out>/samplesheet_fish.csv`**: the input sheet plus a `fish_table` column,
one row per mask whose table is done; it is rewritten after every run.

**Joining with MCQUANT's table** of the same mask:

```python
import numpy as np, pandas as pd

q = pd.read_csv("mcmicro/quantification/mcquant/mccellpose/SAMPLE1_SAMPLE1_mask.csv", index_col="CellID")
f = pd.read_csv("cycif-fish/SAMPLE1/mccellpose/SAMPLE1_mask_fish.csv", index_col="CellID")
assert q.index.isin(f.index).all(), "CellIDs not in the mask: other masks"
d = np.hypot(q.X_centroid - f.X_centroid[q.index], q.Y_centroid - f.Y_centroid[q.index])
assert (d < 3).mean() > 0.95, "centroids differ: the tables were made with other masks"
merged = q.join(f.drop(columns=["X_centroid", "Y_centroid"]))
```

## Steps

| step | input | what it does | output in |
|---|---|---|---|
| `spots` | FISH image | Spotiflow spot detection (GPU, ~25 min/slide) | `<out>/<sample>/spots/` |
| `qc` | FISH image + spots | spot QC image: DNA, FISH channels, spots (`<probe>_spots_p<threshold>`) | `<out>/<sample>/spots/` |
| `fish` | spots + masks | a FISH table + count histogram per mask | `<out>/<sample>/<segmenter>/` |
| `render` | spot QC image + masks + FISH tables | QC image: outlines colored by count, one channel per mask and probe (value = count + 1) | `<out>/<sample>/<segmenter>/` |

Spot detection does not depend on the masks, so it runs once per sample and is
reused for every segmenter. Only `spots` needs the GPU; `dna_channel` only
affects `qc`.

**What made a result**: the spot settings (model, threshold, channels, Spotiflow
version, image) are stored inside each spot table, and in the FISH tables (with
the mask used) when they are parquet: `cycif_fish.counts.read_meta(path)`.
`spots/<sample>-spots-params.json` has the same for reading by eye.

## How runs work: run any time, again and again

`cycif-fish run` looks at every sample and step and:

* **skips** steps that are done,
* **waits** on steps whose inputs don't exist yet (no FISH image yet, masks
  not made yet), and runs what it can,
* **re-runs** steps whose inputs changed (a mask was replaced, a threshold
  changed), and everything downstream of them.

So just run it again whenever something new arrives. What a step was made
from is recorded by file name, size and time, not full path, so the same output
folder can be used from Windows (`//server/share/...`) and from O2 (`/n/files/...`).
`cycif-fish status` (or the GUI) shows `done / stale / ready / waiting` for
every sample and step, and says what each waiting step is missing.

### Updating the segmentation

* **New segmentation** (new method, new parameters): add its rows to the sheet
  with a new `segmenter` name. Results go to `<out>/<sample>/<new name>/` next
  to the old ones; spots are reused.
* **Files overwritten in place**, e.g. mcmicro re-run into the same folder: just
  run again. The changed files are detected and everything that used them is
  redone.

## Install (once)

1. Install pixi: https://pixi.sh. On Windows, in PowerShell:
   `iwr -useb https://pixi.sh/install.ps1 | iex`. On O2:
   `curl -fsSL https://pixi.sh/install.sh | bash`.
2. `git clone https://github.com/Yu-AnChen/cycif-fish`, `cd cycif-fish`, `pixi install`.
   This installs Python, Spotiflow, torch with CUDA, and Qt, about 6 GB.

## Use

### GUI (Windows)

Double-click `gui.cmd` (or `pixi run gui`). Open or create a project file, pick
the sample sheet (**Open** shows it in Excel) and the output folder, then press
**Check status** and **Run**. The log streams in the window. Paths are kept as
typed; relative ones are relative to the project file's folder (shown under the
form), and **Save as…** to another folder adjusts them. **Run** saves the file
first only if something was edited; saving drops comments in the file.

### Command line

```
pixi run cycif-fish status project.toml
pixi run cycif-fish run    project.toml
pixi run cycif-fish run    project.toml --samples SAMPLE1 --steps spots
```

To run from outside the repo, add `--manifest-path C:/path/to/cycif-fish/pyproject.toml`
after `pixi run`.

**No project file needed**: every setting is also a flag.

```
pixi run cycif-fish run --sample-sheet D:/mcmicro/segmentation/samplesheet_segmented.csv --out D:/fish
```

With a project file, flags override it, including its `[overrides.<sample>]` and
the sample sheet. `cycif-fish run --help` lists every setting.

**Counting only**, from spot tables that already exist (e.g. detected on another
machine) and mask(s); no project file, nothing skipped:

```
pixi run cycif-fish count D:/fish/SAMPLE1/spots/SAMPLE1-spots-*.parquet ^
    --mask D:/seg/SAMPLE1_mask.ome.tif D:/seg/SAMPLE1_nucleus_mask.ome.tif -o D:/counts
```

Probe names come from the spot tables.

**Trying other settings**: use a separate output folder, e.g.
`--out D:/fish-test --prob-thresh default 0.5 0.4`. Spots are shared by every
segmenter in one output folder, so changing a spot setting there replaces them
and makes all their results out of date.

### HMS O2

Use Linux paths in the project file and sample sheet, then:

```
o2/submit.sh /n/scratch/users/x/xx123/fish/project.toml
```

This submits a GPU array job for `spots` and, after it, a CPU array job for the
other steps; one task per sample (all its segmenters). Logs go to `logs/` next
to the project file. Resources can be changed with environment variables, e.g.
`GPU_TIME=0-12:00 CPU_MEM=96G o2/submit.sh …`. Re-submitting only redoes what is
not done.

## Project file

Settings, plus where the inputs are. See `examples/mcmicro2-mccellpose.toml`
(with a sample sheet) and `examples/two-cycle-fish.toml` (path patterns instead
of a sheet).

| key | default | |
|---|---|---|
| `out` | | output folder |
| `sample_sheet` | | CSV as above; or give the next four keys as patterns |
| `registered_image` | | image registered to the masks; FISH channels are read from it unless `fish_image` is set |
| `fish_image` | | image with the FISH channels, if not `registered_image` |
| `mask` | | label mask(s), one FISH table each |
| `segmenter` | `mccellpose` | name of the segmentation |
| `samples` | all | sample names; with a sheet, only these of it |
| `table_format` | `csv` | `csv` or `parquet` |
| `dna_channel` | `0` | DNA channel in the FISH image (QC image only) |
| `spot_channels` | `[2, 3, 5]` | FISH channels, **0-based** |
| `spot_names` | `["CEP12", "MDM2", "CDK4"]` | |
| `prob_thresh` | `["default", 0.4, 0.4]` | Spotiflow threshold per channel; lower = more spots |
| `model` | `hybiss` | Spotiflow pretrained model |

**Without a sample sheet**, `registered_image`, `fish_image` and `mask` are
patterns: `{name}` is the sample name and `*` a wildcard that must match exactly
one file (if it matches none, or several, the sample waits). Relative paths are
relative to the project file. `[overrides.<sample>]` changes settings for one
sample, e.g. a FISH image on another drive. In the GUI, separate several masks
with `;`.

## Needs

* NVIDIA GPU for `spots` (8 GB is enough). CPU works but is very slow.
* RAM: about 16 GB for a full TMA slide (a mask is loaded whole); 32 GB is comfortable.
* Disk: about 13 GB of output per slide, almost all of it the two QC images.

## Provenance

The steps come from an earlier in-house FISH analysis (mcmicro-FISH, then
standalone scripts). They use the same Spotiflow version, model, thresholds and
assignment rules; validated against those outputs on a full slide.
