"""Spot detection on the FISH image with Spotiflow (mask-independent).

Same algorithm and settings as the earlier in-house runs
(01-detect-puncta.py): integer peak coordinates, min_distance=1,
per-channel probability threshold, peak intensity read from the raw channel.
"""

import importlib.metadata
import json

import dask.array as da
import numpy as np
import pandas as pd
import skimage.morphology
import zarr


def detect(
    img_path, out, spot_channels, spot_names, dna_channel, prob_thresh, model_name
):
    """Detect spots; `out` is the dict of output paths from pipeline.layout()."""
    import palom
    from spotiflow.model import Spotiflow

    model = Spotiflow.from_pretrained(model_name)
    reader = palom.reader.OmePyramidReader(img_path)
    imgs = reader.pyramid[0][spot_channels]

    model_default = float(np.ravel(model._prob_thresh)[0])
    # "default" (or None) -> model default; Spotiflow is given None so the
    # threshold is bit-identical to the model's own
    thresh = [None if t in (None, "default") else float(t) for t in prob_thresh]

    masks_peak = zarr.zeros(imgs.shape, chunks=imgs.chunksize, dtype="bool")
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
        df.to_parquet(out["spot_tables"][name], engine="pyarrow")

    peaks = da.from_zarr(masks_peak, name=False)
    palom.pyramid.write_pyramid(
        [peaks.astype("uint8")],
        out["spot_mask"],
        pixel_size=reader.pixel_size,
        channel_names=[list(spot_names)],
        downscale_factor=2,
        tile_size=1024,
        save_RAM=True,
        compression="zlib",
        is_mask=True,
    )

    # QC image: DNA, raw FISH channels, dilated spot markers
    mosaics, names = [reader.pyramid[0][dna_channel]], ["DNA"]
    mosaics.append(imgs)
    names.append(list(spot_names))
    for mm, nn in zip(peaks, spot_names):
        mosaics.append(
            mm.map_overlap(
                skimage.morphology.binary_dilation,
                footprint=skimage.morphology.disk(1),
                depth=4,
                boundary=False,
            )
        )
        names.append(f"{nn}_spots")
    palom.pyramid.write_pyramid(
        mosaics,
        out["spot_qc"],
        pixel_size=reader.pixel_size,
        channel_names=names,
        downscale_factor=2,
        tile_size=1024,
        save_RAM=True,
        compression="zlib",
        is_mask=False,
    )

    params = {
        "img_path": str(img_path),
        "spotiflow_version": importlib.metadata.version("spotiflow"),
        "model_name": model_name,
        "sigma": float(model.config.sigma),
        "min_distance": 1,
        "subpix": False,
        "dna_channel": dna_channel,
        "spot_channels": dict(zip(spot_names, spot_channels)),
        "prob_thresh": {
            n: model_default if t is None else t for n, t in zip(spot_names, thresh)
        },
        "prob_thresh_model_default": model_default,
        "n_spots": {
            n: int(len(pd.read_parquet(p, columns=["Y"])))
            for n, p in out["spot_tables"].items()
        },
    }
    out["spot_params"].write_text(json.dumps(params, indent=2))
