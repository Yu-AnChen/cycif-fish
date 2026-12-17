"""QC image: spot QC channels + object outlines colored by spot count
(from 05-render-count-mask.py). View in napari / QuPath / Minerva;
outline value = count + 1 (0 is background)."""

import numpy as np
import scipy.ndimage as ndi
import skimage.morphology

from .counts import read_table


def mask_to_contour(mask):
    d = skimage.morphology.disk(1).astype(bool)
    e = skimage.morphology.disk(2).astype(bool)
    return np.where(
        ndi.grey_dilation(mask, footprint=d) == ndi.grey_erosion(mask, footprint=e),
        0,
        mask,
    )


def _recolor(mask, indexer):
    return indexer[mask]


def render(qc_img, masks, fish_path, out_path):
    """masks: {suffix: mask path} as in counts.fish_table()."""
    import ome_types
    import palom

    fish = read_table(fish_path)
    reader = palom.reader.OmePyramidReader(qc_img)
    mosaics = [reader.pyramid[0]]
    names = [
        [c.name for c in ome_types.from_tiff(reader.path).images[0].pixels.channels]
    ]
    for sfx, mask_path in masks.items():
        level0 = palom.reader.OmePyramidReader(mask_path).pyramid[0].squeeze()
        contour = level0.map_blocks(mask_to_contour, dtype=level0.dtype)
        cols = [c for c in fish.columns if c.startswith("count_") and c.endswith(sfx)]
        df = fish[cols].astype("uint16") + 1
        for col in cols:
            idx = np.zeros(df.index.max() + 1, dtype="uint16")
            idx[df.index.values] = df[col].values
            mosaics.append(contour.map_blocks(_recolor, indexer=idx, dtype="uint16"))
            names.append(col)
    palom.pyramid.write_pyramid(
        mosaics,
        output_path=out_path,
        pixel_size=reader.pixel_size,
        channel_names=names,
        is_mask=True,
    )
