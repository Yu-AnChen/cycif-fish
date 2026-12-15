# cycif-fish

FISH spot counts and single-cell quantification for 2-cycle CyCIF + FISH slides:
cycle-1 (CyCIF), cycle-2 (FISH, registered to cycle-1), plus nucleus and cell
label masks from cycle-1 (usually mccellpose in mcmicro 2.0).

For each slide it produces **one table, one row per cell**: cycle-1 and cycle-2
mean intensities, morphology, and for each FISH probe the spot count and summed
peak intensity in the nucleus (`_nuc`) and in the whole cell (`_cell`).

## Steps

| step | input | what it does | where |
|---|---|---|---|
| `spots` | cycle-2 | Spotiflow spot detection + QC image (GPU, slowest) | `<out>/<slide>/spots/` |
| `quant1` | cycle-1 + masks | mean intensity per cell and nucleus (mcquant) | `<out>/<slide>/<seg_tag>/quant/` |
| `quant2` | cycle-2 + masks | same for cycle-2 | `…/quant/` |
| `counts` | spots + masks | spots per nucleus and per cell, histograms | `…/counts/` |
| `render` | spots + masks + counts | QC image: outlines colored by count (value = count + 1) | `…/<slide>-spots-qc-counts.ome.tif` |
| `merge` | quant + counts | **the result**: `<slide>-<seg_tag>-merged.csv` | `…/` |

Spot detection does not depend on the masks, so it runs once per slide.

## How runs work: run any time, again and again

`cycif-fish run` looks at every slide and step and:

* **skips** steps that are done,
* **waits** on steps whose inputs don't exist yet (no cycle-2 image yet, masks
  not made yet), and runs what it can,
* **re-runs** steps whose inputs changed (a mask was replaced, a threshold
  changed), and everything downstream of them.

So just run it again whenever something new arrives. `cycif-fish status` (or
the GUI) shows `done / stale / ready / waiting` for every slide and step, and
says what each waiting step is missing.

### Updating the segmentation

* **New segmentation version** (new method, new parameters): point
  `nucleus_mask`/`cell_mask` at the new masks and set a new `seg_tag`. Results
  go to `<out>/<slide>/<new tag>/` next to the old ones. Spots are reused.
* **Masks overwritten in place**, e.g. mcmicro re-run into the same folder: same
  tag, just run again. The changed masks are detected and everything that
  used them is redone.

## Install (once)

1. Install pixi: https://pixi.sh. On Windows, in PowerShell:
   `iwr -useb https://pixi.sh/install.ps1 | iex`. On O2:
   `curl -fsSL https://pixi.sh/install.sh | bash`.
2. `git clone <this repo>`, `cd cycif-fish`, `pixi install`.
   This installs Python, Spotiflow, torch with CUDA, and Qt, about 6 GB.

## Use

### GUI (Windows)

Double-click `gui.cmd` (or `pixi run gui`). Open or create a project file, fill
in the paths, list the slides, then press **Check status** and **Run**. The log
streams in the window.

### Command line

```
pixi run cycif-fish status project.toml
pixi run cycif-fish run    project.toml
pixi run cycif-fish run    project.toml --slides SLIDE3 --steps spots
pixi run cycif-fish init   new-project.toml --out D:/out --slides LSP1 LSP2
```

To run from outside the repo, add `--manifest-path C:/path/to/cycif-fish/pyproject.toml`
after `pixi run`.

**No project file needed for a single slide**: every setting is also a flag.

```
pixi run cycif-fish run --slides SLIDE3 --out D:/out ^
    --cycle1 D:/SLIDE3.ome.tiff --cycle2 D:/SLIDE3-cycle-2.ome.tif ^
    --nucleus-mask D:/seg/SLIDE3_nucleus_mask.ome.tif --cell-mask D:/seg/SLIDE3_mask.ome.tif
```

With a project file, flags override it, e.g. `--seg-tag test --prob-thresh default 0.5 0.4`.
`cycif-fish run --help` lists every setting.

### HMS O2

Use Linux paths in the project file, then:

```
o2/submit.sh /n/scratch/users/x/xx123/fish/project.toml
```

This submits a GPU array job for `spots` and, after it, a CPU array job for the
other steps; one task per slide. Logs go to `logs/` next to the project file.
Resources can be changed with environment variables, e.g.
`GPU_TIME=0-12:00 CPU_MEM=128G o2/submit.sh …`. Re-submitting only redoes what is
not done.

## Project file

See `examples/mcmicro2-mccellpose.toml` (template) and `examples/two-cycle-fish.toml`
(a 2-cycle CyCIF + FISH study). Path values can use `{name}` for the slide name and `*` as a
wildcard; a wildcard must match exactly one file, and if it matches none the
slide waits. `[overrides.<slide>]` changes settings for one slide.

| key | default | |
|---|---|---|
| `out` | | output folder |
| `cycle1`, `cycle2` | | images; cycle-2 registered to cycle-1 (same pixel grid) |
| `nucleus_mask`, `cell_mask` | | label masks with matching IDs (mccellpose: `{name}_nucleus_mask.ome.tif`, `{name}_mask.ome.tif`) |
| `seg_tag` | `mccellpose` | name of the segmentation version |
| `markers1`, `markers2` | channel names from the image | marker-name csv (`marker_name` column, or one name per line) |
| `dna_channel` | `0` | DNA channel in cycle-2 (QC image only) |
| `spot_channels` | `[2, 3, 5]` | FISH channels in cycle-2, **0-based** |
| `spot_names` | `["CEP12", "MDM2", "CDK4"]` | |
| `prob_thresh` | `["default", 0.4, 0.4]` | Spotiflow threshold per channel; lower = more spots |
| `model` | `hybiss` | Spotiflow pretrained model |

## Needs

* NVIDIA GPU for `spots` (8 GB is enough). CPU works but is very slow.
* RAM: about 32 GB for a full TMA slide (each mask is loaded whole); 64 GB is comfortable.
* Disk: about 15 GB of output per slide, mostly the two QC images.

## Provenance

The steps come from an earlier in-house FISH analysis (mcmicro-FISH, then
standalone scripts). They use the same Spotiflow version,
model, thresholds and assignment rules. `quant.py` is a port of mcquant
(labsyspharm/quantification), mean intensity only.
