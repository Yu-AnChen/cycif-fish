# cycif-fish

Counts FISH spots per cell. You give it the FISH image and the segmentation
masks (usually from mcmicro); it gives one table per mask with, per probe, the
number of spots in each cell and their summed intensity.

- [Install](#install-once) (once)
- [First run](#first-run)
- [Settings](#settings): channels, probe names, thresholds; come back here when they change
- [Sample sheet](#sample-sheet)
- [Outputs](#outputs)
- [Running again, new masks, O2](#running-again)
- [References](#references)

## Install (once)

1. Install pixi (https://pixi.sh). Windows, in PowerShell:
   `iwr -useb https://pixi.sh/install.ps1 | iex`. O2:
   `curl -fsSL https://pixi.sh/install.sh | bash`.
2. Get this folder: `git clone https://github.com/Yu-AnChen/cycif-fish`, or on
   GitHub **Code → Download ZIP** and unzip it.
3. Open PowerShell in that folder (type `powershell` in Explorer's address bar)
   and run `pixi install` (about 6 GB: Python, Spotiflow, torch with CUDA, Qt).
4. Check the GPU is found: `pixi run python -c "import torch; print(torch.cuda.is_available())"`
   should print `True`.

**Version**: `pixi run cycif-fish --version` (also in the GUI title and at the
start of every run log). Calendar versions from the git tags, year.month.release:
`v2026.12.1` → `2026.12.1`; commits after it → `2026.12.2.devN+g<commit>`.
The version is recorded with the results.

**Updating**: `git pull`, then `pixi reinstall cycif-fish` so the version
recorded with new results is right. With a ZIP: download the new one.

## First run

1. **Sample sheet**: use mcmicro's `segmentation/samplesheet_segmented.csv`. If
   the FISH channels are in another image (e.g. cycle-2 of a 2-cycle slide),
   copy the sheet next to your project, add a `fish_image` column and fill it in
   on **every** row ([Sample sheet](#sample-sheet)).
2. **Project file**: in the GUI (double-click `gui.cmd`), fill in `out`,
   `sample_sheet` and the [FISH channel settings](#settings), then **Save as…**.
   Or copy `examples/mcmicro2-mccellpose.toml` and edit it in Notepad; write
   paths with `/` (`"D:/fish/out"`), or in single quotes if pasted from Explorer
   (`'D:\fish\out'`).
3. **Run**: in the GUI, press **Check status**, then **Run**. Or from the
   cycif-fish folder:
   ```
   pixi run cycif-fish status D:/fish/project.toml
   pixi run cycif-fish run    D:/fish/project.toml
   ```
   `status` says what is done and what each sample is still waiting for.
   Spot detection takes about 25 min per slide on the GPU. When every step is
   `done`, look at the QC images ([Outputs](#outputs)) before using the tables.

**New panel or new slides**: copy the project file, give it a new `out` folder
and sheet, and update the FISH channel settings.

## Settings

In the project file, the GUI form, or as `--flags` on the command line (e.g.
`--spot-channels 2 3 5`). This is `examples/mcmicro2-mccellpose.toml`:

```toml
# cycif-fish project file (examples/mcmicro2-mccellpose.toml). Copy it and set the
# lines marked <-. A setting left out uses the value shown here (out and
# sample_sheet have none). Paths: write them with / ("D:/fish"), or in single
# quotes when they contain \ ('D:\fish'). Relative paths are relative to this file.

# --- inputs and output ---------------------------------------------------------
out = "D:/fish-project/cycif-fish"          # <- output folder
sample_sheet = "D:/fish-project/mcmicro/segmentation/samplesheet_segmented.csv"
                                            # <- mcmicro's sheet, or your copy with a fish_image column
# samples = ["SAMPLE1", "SAMPLE2"]          # only these samples of the sheet (default: all)
table_format = "csv"                        # or "parquet"

# --- FISH channels: check for every new panel -----------------------------------
spot_channels = [2, 3, 5]                   # <- FISH channels in the FISH image, 0-based
spot_names = ["CEP12", "MDM2", "CDK4"]      # <- probe names, same order
prob_thresh = ["default", 0.4, 0.4]         # per channel; lower = more spots; "default" = model's
dna_channel = 0                             # DNA channel in the FISH image (QC image only)
model = "hybiss"                            # Spotiflow pretrained model
```

**Counting channels**: in the **FISH image** (`fish_image` if set, else
`registered_image`), starting at 0: open it in QuPath, napari or Fiji and count
its channels from 0. If the FISH image is mcmicro's registered image, its
`markers.csv` gives the order: data row 1 = channel 0.

**Choosing `prob_thresh`**: run, then open `<out>/<sample>/spots/<sample>-spots-qc.ome.tif`
and compare each FISH channel with its `<probe>_spots_p<threshold>` channel.
Missed spots: lower it (e.g. 0.3); spots on background: raise it (e.g. 0.5).

Changing `spot_channels`, `spot_names`, `prob_thresh` or `model` re-runs spot
detection, replacing the earlier spots and everything made from them. To try
settings without touching results, use another output folder, e.g.
`--out D:/fish-test --prob-thresh default 0.5 0.4`.

Relative paths in the project file are relative to the file; on the command
line, to the current folder. Command-line flags override the file.
`cycif-fish run --help` lists everything.

## Sample sheet

mcmicro writes `<outdir>/segmentation/samplesheet_segmented.csv`, one row per mask:

```csv
sample,registered_image,mask,segmenter
SAMPLE1,D:/mcmicro/registration/ashlar/SAMPLE1.ome.tif,D:/mcmicro/segmentation/mccellpose/SAMPLE1_mask.ome.tif,mccellpose
SAMPLE1,D:/mcmicro/registration/ashlar/SAMPLE1.ome.tif,D:/mcmicro/segmentation/mccellpose/SAMPLE1_nucleus_mask.ome.tif,mccellpose
```

* FISH channels are read from `registered_image`, or from **`fish_image`** if
  you add that column; then fill it in on every row of a sample, the same path
  (see `examples/samplesheet.csv`). The FISH image must be registered to the
  masks: aligned, same pixel size and image size.
* Rows with a different `segmenter` give results side by side; spots are
  detected once per sample.
* Only these five columns are allowed (no notes column); sample names can't
  contain spaces.
* Edit it in Excel if you like; save as CSV. Paths can be on any drive;
  relative paths are relative to the sheet.

**No sheet?** (Advanced.) Give path patterns in the project file instead, with `{name}` for
the sample name and `*` as a wildcard that must match exactly one file; see
`examples/two-cycle-fish.toml` (patterns only; with a sheet, use
`examples/mcmicro2-mccellpose.toml`). Keys: `registered_image`, `fish_image`, `mask`
(a list), `segmenter` (default `mccellpose`), `samples`. `[overrides.<sample>]` changes
any setting for one sample.

## Outputs

In `<out>/<sample>/<segmenter>/`, per mask:

**`<mask name>_fish.csv`**, e.g. `SAMPLE1_mask_fish.csv`: one row per object in
the mask, indexed by `CellID`, and per probe:

| column | |
|---|---|
| `count_<probe>` | spots whose peak pixel is in the object |
| `sum_peak_int_<probe>` | summed raw FISH intensity at those peak pixels |

plus `X_centroid`, `Y_centroid`. Also `<mask name>_fish-histogram.pdf`, and
`<sample>-spots-qc-counts.ome.tif`: the QC image with outlines colored by count
(value = count + 1), for napari, QuPath or Minerva.

In `<out>/<sample>/spots/`: the spots per probe (`<sample>-spots-<probe>.parquet`),
the spot QC image (`<sample>-spots-qc.ome.tif`: DNA, FISH channels, detected
spots), and `<sample>-spots-params.json` with the settings used.

**`<out>/samplesheet_fish.csv`**: the input sheet plus a `fish_table` column.

**`<out>/logs/<date>-<time>-run.log`**: everything a run printed (version,
command, each step's timing, errors and warnings, the final status), one file
per run. Look here first when a step FAILED.

**Joining with MCQUANT's table** of the same mask:

```python
import numpy as np, pandas as pd

q = pd.read_csv("mcmicro/quantification/mcquant/mccellpose/SAMPLE1_SAMPLE1_mask.csv", index_col="CellID")
f = pd.read_csv("fish/SAMPLE1/mccellpose/SAMPLE1_mask_fish.csv", index_col="CellID")
assert q.index.isin(f.index).all(), "CellIDs not in the mask: other masks"
d = np.hypot(q.X_centroid - f.X_centroid[q.index], q.Y_centroid - f.Y_centroid[q.index])
assert (d < 3).mean() > 0.95, "centroids differ: the tables were made with other masks"
merged = q.join(f.drop(columns=["X_centroid", "Y_centroid"]))
```

## Running again

Run whenever something new arrives. Each run:

* **skips** what is done,
* **waits** on samples whose images or masks don't exist yet,
* **re-runs** what used a file or setting that changed, and only that.

`status` (or the GUI grid) shows `done / stale / ready / waiting` per sample and
step; hover a cell in the GUI for the reason. The same output folder can be used
from Windows and from O2.

**New segmentation**: add its rows to the sheet with a new `segmenter` name;
results go next to the old ones and spots are reused. Masks **overwritten in
place**: just run again.

**Steps**: `spots` (GPU) → `qc` (spot QC image) → `fish` (tables) → `render`
(count QC image). `--steps spots` runs only the GPU part. To redo steps that are
done, tick **force** in the GUI (or `--force`).

**Counting only**, from existing spot tables, no project file:

```
pixi run cycif-fish count D:/fish/SAMPLE1/spots/SAMPLE1-spots-*.parquet ^
    --mask D:/seg/SAMPLE1_mask.ome.tif D:/seg/SAMPLE1_nucleus_mask.ome.tif -o D:/counts
```

**From outside the repo folder**: `pixi run --manifest-path C:/path/to/cycif-fish/pyproject.toml cycif-fish ...`

### HMS O2

Use Linux paths in the project file and sheet, then
`o2/submit.sh /n/scratch/users/x/xx123/fish/project.toml`. It submits spot
detection as a GPU array job and the rest as a CPU array job after it, one task
per sample; SLURM logs go to `logs/` next to the project file, and each task
also writes its run log to `<out>/logs/`. Change resources with
e.g. `GPU_TIME=0-12:00 CPU_MEM=48G o2/submit.sh …`. The defaults (16 GB for
spots, 24 GB for the rest) fit a 36k × 61k px slide, which peaks at about 12 GB;
memory grows with the image's pixel count. Re-submitting only redoes
what is not done.

## Needs

* NVIDIA GPU for spot detection (8 GB is enough). CPU works but is very slow.
* RAM: about 16 GB for a full TMA slide; 32 GB is comfortable.
* Disk: about 13 GB of output per slide, almost all of it the two QC images.

## References

Spots are detected with **Spotiflow** (pretrained `hybiss` model by default).
If you use the results, please cite:

> Dominguez Mantes, A., Herrera, A., Khven, I., Schlaeppi, A., Kyriacou, E.,
> Tsissios, G., Skoufa, E., Santangeli, L., Buglakova, E., Durmus, E.B.,
> Manley, S., Kreshuk, A., Arendt, D., Aztekin, C., Lingner, J., La Manno, G. &
> Weigert, M. Spotiflow: accurate and efficient spot detection for fluorescence
> microscopy with deep stereographic flow regression. *Nature Methods* (2025).
> https://doi.org/10.1038/s41592-025-02662-x

Spotiflow: https://github.com/weigertlab/spotiflow. Masks are expected from
mcmicro (https://github.com/nf-core/mcmicro).

## Provenance

The steps come from an earlier in-house FISH analysis (mcmicro-FISH, then
standalone scripts). Same Spotiflow version, model, thresholds and assignment
rules; validated against those outputs on a full slide.

What made a result is stored with it: the cycif-fish and Spotiflow versions,
model, thresholds and channels in `spots/<sample>-spots-params.json` and inside
each spot table and parquet FISH table (`cycif_fish.counts.read_meta(path)`).
