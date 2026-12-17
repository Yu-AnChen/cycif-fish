"""QC image: spot QC channels + cell outlines colored by spot count
(from 05-render-count-mask.py). View in napari / QuPath / Minerva;
outline value = count + 1 (0 is background)."""

import numpy as np
import pandas as pd
import scipy.ndimage as ndi
import skimage.morphology

# cells without any spot are not in the counts table: render as count 0 (+1)
MISSING_VALUE = 1


def mask_to_contour(mask):
    d = skimage.morphology.disk(1).astype(bool)
    e = skimage.morphology.disk(2).astype(bool)
    return np.where(
        ndi.grey_dilation(mask, footprint=d) == ndi.grey_erosion(mask, footprint=e),
        0,
        mask,
    )


def _recolor(mask, indexer):
    out = np.full(mask.shape, MISSING_VALUE, dtype=indexer.dtype)
    valid = mask < len(indexer)
    out[valid] = indexer[mask[valid]]
    return out


def render(qc_img, masks, counts, out_path):
    """masks / counts: {suffix: path}, e.g. {"_nuc": nucleus mask, "_cell": cell mask}."""
    import ome_types
    import palom

    reader = palom.reader.OmePyramidReader(qc_img)
    mosaics = [reader.pyramid[0]]
    names = [
        [c.name for c in ome_types.from_tiff(reader.path).images[0].pixels.channels]
    ]
    for sfx, mask_path in masks.items():
        level0 = palom.reader.OmePyramidReader(mask_path).pyramid[0].squeeze()
        contour = level0.map_blocks(mask_to_contour, dtype=level0.dtype)
        df = (
            pd.read_parquet(counts[sfx]).filter(like="count").round().astype("uint16")
            + 1
        )
        for col in df.columns:
            idx = np.full(df.index.max() + 1, MISSING_VALUE, dtype="uint16")
            idx[df.index.values] = df[col].values
            idx[0] = 0
            mosaics.append(contour.map_blocks(_recolor, indexer=idx, dtype="uint16"))
            names.append(f"{col}{sfx}")
    palom.pyramid.write_pyramid(
        mosaics,
        output_path=out_path,
        pixel_size=reader.pixel_size,
        channel_names=names,
        is_mask=True,
    )
