"""Per-object FISH table, one per mask.

One row per object (every label in the mask, CellID), per probe
  count_<probe>         spots whose peak pixel falls in the object
  sum_peak_int_<probe>  sum of the raw FISH intensity at those peak pixels
plus X_centroid / Y_centroid, to check a join with mcquant's table of the same
mask (same CellIDs, same centroids).
"""

import functools
import json

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import skimage.measure
import tifffile

from . import __version__


def read_table(path):
    path = str(path)
    df = (
        pd.read_parquet(path)
        if path.endswith((".parquet", ".pq"))
        else pd.read_csv(path)
    )
    if "CellID" in df.columns:
        df = df.set_index("CellID")
    elif df.index.name != "CellID":
        raise ValueError(f"{path}: no CellID column")
    return df


META_KEY = b"cycif_fish"


def write_table(df, path, meta=None):
    """csv or parquet by extension; parquet also stores `meta` (settings, inputs)."""
    path = str(path)
    if not path.endswith(".parquet"):
        return df.to_csv(path)
    t = pa.Table.from_pandas(df)
    if meta:
        t = t.replace_schema_metadata(
            {**t.schema.metadata, META_KEY: json.dumps(meta).encode()}
        )
    pq.write_table(t, path)


def read_meta(path):
    """What write_table stored; {} for csv or tables from elsewhere."""
    if not str(path).endswith((".parquet", ".pq")):
        return {}
    m = pq.read_schema(path).metadata or {}
    return json.loads(m.get(META_KEY, b"{}"))


def assign_spots(spot_table, labeled_mask, name):
    df = pd.read_parquet(spot_table, engine="pyarrow")
    df["mask_id"] = labeled_mask[tuple(df[["Y", "X"]].values.T)]
    df = df.query("(mask_id > 0) & (channel_intensity > 0)")
    gb = df[["channel_intensity"]].groupby(df["mask_id"])
    out = gb.sum()
    out[f"count_{name}"] = gb.size()
    return out.rename(columns={"channel_intensity": f"sum_peak_int_{name}"})


def fish_table(spot_tables, mask_path, out_path, qc_pdf):
    """spot_tables: {probe: parquet}; one mask -> one table + count histogram."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    meta = {
        "spot_tables": {n: read_meta(p) for n, p in spot_tables.items()},
        "mask": str(mask_path),
        "cycif_fish_version": __version__,
    }
    mask = tifffile.imread(mask_path)
    for m in meta["spot_tables"].values():
        if "image_shape" in m and mask.shape != tuple(m["image_shape"]):
            raise ValueError(
                f"{mask_path.name} is {mask.shape} px but the FISH image is "
                f"{tuple(m['image_shape'])}: they must be on the same pixel grid"
            )
    props = skimage.measure.regionprops_table(mask, properties=("label", "centroid"))
    ids = pd.Index(props["label"], name="CellID")
    dfs = [assign_spots(p, mask, n) for n, p in spot_tables.items()]
    del mask
    df = functools.reduce(lambda l, r: l.join(r, how="outer"), dfs)
    df = df.reindex(ids).fillna(0).round(2)
    count_cols = df.filter(like="count_").columns
    df[count_cols] = df[count_cols].astype("int64")

    with plt.rc_context({"font.size": 6}):
        df[count_cols].hist(bins=np.linspace(-0.5, 19.5, 21))
        fig = plt.gcf()
        fig.suptitle(f"Spot counts per object - {mask_path.name}")
        for ax in fig.axes:
            ax.set_xticks(range(21))
        fig.tight_layout()
        fig.savefig(qc_pdf)
        plt.close("all")

    df["X_centroid"] = np.round(props["centroid-1"], 2)
    df["Y_centroid"] = np.round(props["centroid-0"], 2)
    write_table(df.sort_index(), out_path, meta)
    return df.shape
