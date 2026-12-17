"""Mean intensity per cell and channel: a port of mcquant.

Same computation and column layout as labsyspharm/quantification
(CommandSingleCellExtraction.py, mean intensity only): CellID, one column per
marker, then X/Y centroid and morphology. Kept here so the whole workflow runs
in one environment on Windows and Linux.
"""

import pandas as pd
import skimage.measure
import tifffile

MORPHOLOGY = {
    "X_centroid": "centroid-1",
    "Y_centroid": "centroid-0",
    "Area": "area",
    "MajorAxisLength": "major_axis_length",
    "MinorAxisLength": "minor_axis_length",
    "Eccentricity": "eccentricity",
    "Solidity": "solidity",
    "Extent": "extent",
    "Orientation": "orientation",
}
MORPH_PROPS = [
    "label",
    "centroid",
    "area",
    "major_axis_length",
    "minor_axis_length",
    "eccentricity",
    "solidity",
    "extent",
    "orientation",
]


def n_channels(image):
    shape = tifffile.TiffFile(image).series[0].shape
    return 1 if len(shape) == 2 else min(shape)


def channel_names(image, markers_csv=None):
    """Names from a marker csv (`marker_name` column, or one name per line),
    else from the image's OME-XML. Duplicates get _2, _3, ... like mcquant."""
    if markers_csv:
        df = pd.read_csv(markers_csv)
        if "marker_name" in df:
            names = list(df.marker_name)
        elif df.shape[1] == 1:
            names = list(pd.read_csv(markers_csv, header=None).iloc[:, 0])
        else:
            raise ValueError(f"{markers_csv} must have a marker_name column")
    else:
        import ome_types

        channels = ome_types.from_tiff(image).images[0].pixels.channels
        names = [c.name or f"channel_{i}" for i, c in enumerate(channels)]
    names = [str(n) for n in names]
    if len(names) != n_channels(image):
        raise ValueError(
            f"{len(names)} marker names but {n_channels(image)} channels in {image}"
        )
    return [
        n if names.count(n) == 1 else f"{n}_{names[:i].count(n) + 1}"
        for i, n in enumerate(names)
    ]


def quantify(image, masks, outputs, markers_csv=None):
    """masks / outputs: {mask_name: path}; writes one csv per mask."""
    names = channel_names(image, markers_csv)
    loaded = {k: tifffile.imread(p) for k, p in masks.items()}
    means = {k: [] for k in loaded}
    for z, name in enumerate(names):
        img = tifffile.imread(image, key=z)
        for k, m in loaded.items():
            means[k].append(
                skimage.measure.regionprops_table(
                    m, img, properties=("intensity_mean",)
                )["intensity_mean"]
            )
        print(f"  channel {z + 1}/{len(names)} {name}", flush=True)
    for k, m in loaded.items():
        props = skimage.measure.regionprops_table(m, properties=MORPH_PROPS)
        df = pd.DataFrame({"CellID": props["label"], **dict(zip(names, means[k]))})
        for new, old in MORPHOLOGY.items():
            df[new] = props[old]
        df.to_csv(outputs[k], index=False)
