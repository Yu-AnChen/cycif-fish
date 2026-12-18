"""Spot detection on the FISH image with Spotiflow (mask-independent), and the
spot QC image.

Same algorithm and settings as the earlier in-house runs
(01-detect-puncta.py): integer peak coordinates, min_distance=1,
per-channel probability threshold, peak intensity read from the raw channel.
The settings travel with each spot table as parquet metadata (counts.read_meta).
"""

import importlib.metadata
import json

import dask.array as da
import numpy as np
import pandas as pd
import skimage.morphology
import zarr

from . import __version__
from .counts import read_meta, write_table


def detect(img_path, out, spot_channels, spot_names, prob_thresh, model_name):
    """Detect spots; `out` is the dict of output paths from pipeline.layout()."""
    import palom
    from spotiflow.model import Spotiflow

    model = Spotiflow.from_pretrained(model_name)
    reader = palom.reader.OmePyramidReader(img_path)
    imgs = reader.pyramid[0][spot_channels]

    model_default = float(np.ravel(model._prob_thresh)[0])
    # "default" -> model default; Spotiflow is given None so the threshold is
    # bit-identical to the model's own
    thresh = [None if t == "default" else float(t) for t in prob_thresh]
    params = {
        "img_path": str(img_path),
        "image_shape": list(imgs.shape[1:]),
        "cycif_fish_version": __version__,
        "spotiflow_version": importlib.metadata.version("spotiflow"),
        "model_name": model_name,
        "sigma": float(model.config.sigma),
        "min_distance": 1,
        "subpix": False,
        "spot_channels": dict(zip(spot_names, spot_channels)),
        "prob_thresh": {
            n: model_default if t is None else t for n, t in zip(spot_names, thresh)
        },
        "prob_thresh_model_default": model_default,
    }

    masks_peak = zarr.zeros(imgs.shape, chunks=imgs.chunksize, dtype="bool")
    n_spots = {}
    for ii, (img, name) in enumerate(zip(imgs, spot_names)):
        print(f"  detecting {name} (channel {spot_channels[ii]})", flush=True)
        coords, details = model.predict(
            img, subpix=False, min_distance=1, prob_thresh=thresh[ii]
        )
        coords = np.int32(coords)
        masks_peak.vindex[ii, coords.T[0], coords.T[1]] = True

        df = pd.DataFrame()
        df[["Y", "X"]] = coords.astype("int32")
        df["prob_spotiflow"] = details.prob.astype("float32")
        # spotiflow coordinates are unsorted; boolean indexing below is row-major
        df.sort_values(["Y", "X"], inplace=True)
        df["channel_intensity"] = img[
            da.from_zarr(masks_peak, name=False)[ii]
        ].compute()
        n_spots[name] = len(df)
        write_table(
            df,
            out["spot_tables"][name],
            params | {"probe": name, "n_spots": len(df)},
        )

    params["n_spots"] = n_spots
    out["spot_params"].write_text(json.dumps(params, indent=2))


def qc_image(img_path, spot_tables, out_path, dna_channel, spot_channels):
    """DNA, raw FISH channels, dilated spot markers named <probe>_spots_p<thresh>."""
    import palom

    reader = palom.reader.OmePyramidReader(img_path)
    imgs = reader.pyramid[0][spot_channels]
    peaks = zarr.zeros(imgs.shape, chunks=imgs.chunksize, dtype="bool")
    names = ["DNA", list(spot_tables)]
    markers = []
    for ii, (name, path) in enumerate(spot_tables.items()):
        df = pd.read_parquet(path, columns=["Y", "X"])
        peaks.vindex[ii, df["Y"].values, df["X"].values] = True
        markers.append(
            da.from_zarr(peaks, name=False)[ii].map_overlap(
                skimage.morphology.binary_dilation,
                footprint=skimage.morphology.disk(1),
                depth=4,
                boundary=False,
            )
        )
        thr = read_meta(path).get("prob_thresh", {}).get(name)
        names.append(f"{name}_spots" + (f"_p{thr:.2f}" if thr is not None else ""))
    palom.pyramid.write_pyramid(
        [reader.pyramid[0][dna_channel], imgs, *markers],
        out_path,
        pixel_size=reader.pixel_size,
        channel_names=names,
        downscale_factor=2,
        tile_size=1024,
        save_RAM=True,
        compression="zlib",
        is_mask=False,
    )
