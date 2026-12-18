"""Per-object FISH table, and merging it with an existing quantification table.

FISH table: one row per object (every label in the mask(s), CellID), per probe
  count_<probe>         spots whose peak pixel falls in the object
  sum_peak_int_<probe>  sum of the raw FISH intensity at those peak pixels
With nucleus + cell masks (same IDs) the columns get _nuc / _cell suffixes.
X_centroid / Y_centroid (cell mask, else nucleus mask) are kept for checking
that a quantification table was made with the same masks.
"""

import functools
import json

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import skimage.measure
import tifffile

# mcquant morphology columns: identical across tables made with the same mask
MORPHOLOGY = [
    "X_centroid",
    "Y_centroid",
    "column_centroid",
    "row_centroid",
    "Area",
    "MajorAxisLength",
    "MinorAxisLength",
    "Eccentricity",
    "Solidity",
    "Extent",
    "Orientation",
]
# a quant table whose centroids are further than this (median, px) from the
# mask's was not made with these masks
MAX_MEDIAN_CENTROID_DIST = 5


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


def fish_table(spot_tables, masks, out_path, qc_pdfs):
    """spot_tables: {probe: parquet}; masks: {suffix: mask path} ("" for a single
    mask, "_nuc"/"_cell" for two); qc_pdfs: {suffix: histogram pdf}."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    meta = {"spot_tables": {n: read_meta(p) for n, p in spot_tables.items()}}
    meta["masks"] = {sfx or "mask": str(p) for sfx, p in masks.items()}
    image_shapes = {
        tuple(m["image_shape"])
        for m in meta["spot_tables"].values()
        if "image_shape" in m
    }
    blocks, centroids = [], None
    for sfx, mask_path in masks.items():
        mask = tifffile.imread(mask_path)
        for shape in image_shapes:
            if mask.shape != shape:
                raise ValueError(
                    f"{mask_path.name} is {mask.shape} px but the FISH image is "
                    f"{shape}: they must be on the same pixel grid"
                )
        props = skimage.measure.regionprops_table(
            mask, properties=("label", "centroid")
        )
        ids = pd.Index(props["label"], name="CellID")
        dfs = [assign_spots(p, mask, n) for n, p in spot_tables.items()]
        df = functools.reduce(lambda l, r: l.join(r, how="outer"), dfs)
        df = df.reindex(ids).fillna(0).round(2)
        blocks.append(df.add_suffix(sfx))
        if centroids is None or sfx == "_cell":
            centroids = pd.DataFrame(
                {"X_centroid": props["centroid-1"], "Y_centroid": props["centroid-0"]},
                index=ids,
            )
        del mask

        with plt.rc_context({"font.size": 6}):
            df.filter(like="count_").hist(bins=np.linspace(-0.5, 19.5, 21))
            fig = plt.gcf()
            fig.suptitle(f"Spot counts per object - {mask_path.name}")
            for ax in fig.axes:
                ax.set_xticks(range(21))
            fig.tight_layout()
            fig.savefig(qc_pdfs[sfx])
            plt.close("all")

    out = pd.concat(blocks, axis=1).sort_index()
    count_cols = out.filter(like="count_").columns
    # an ID present in only one of the two masks gets 0 for the other
    out = out.fillna(0)
    out[count_cols] = out[count_cols].astype("int64")
    out = out.join(centroids.round(2))
    write_table(out, out_path, meta)
    return out.shape


def merge(fish_path, quant_paths, out_path):
    """Existing quantification table(s) + FISH table, joined on CellID; rows are
    the quantification table's. Fails if the table was not made with these masks."""
    fish = read_table(fish_path)
    tables = [read_table(p) for p in quant_paths]
    q = tables[0]
    for i, t in enumerate(tables[1:], 2):
        if not t.index.sort_values().equals(q.index.sort_values()):
            raise ValueError(
                f"{quant_paths[i - 1]} has different CellIDs than {quant_paths[0]}"
            )
        t = t.drop(columns=[c for c in MORPHOLOGY if c in t.columns])
        q = q.join(
            t.rename(columns={c: f"{c}_{i}" for c in t.columns if c in q.columns})
        )

    unknown = q.index.difference(fish.index)
    if len(unknown):
        raise ValueError(
            f"{len(unknown)} of {len(q)} CellIDs in the quantification table are not in "
            f"the mask(s), e.g. {list(unknown[:5])}: the table was made with other masks"
        )
    if {"X_centroid", "Y_centroid"} <= set(q.columns):
        f = fish.loc[q.index]
        dist = np.hypot(
            q["X_centroid"] - f["X_centroid"], q["Y_centroid"] - f["Y_centroid"]
        )
        med = float(np.nanmedian(dist))
        if med > MAX_MEDIAN_CENTROID_DIST:
            raise ValueError(
                f"centroids in the quantification table are a median {med:.1f} px from the "
                "mask's: the table was made with other masks"
            )
        print(f"  centroid check: median distance {med:.2f} px")
    else:
        print(
            "  no X_centroid/Y_centroid in the quantification table: only CellIDs checked"
        )
    n_missing = len(fish.index.difference(q.index))
    if n_missing:
        print(
            f"  note: {n_missing} objects in the mask(s) are not in the quantification table (left out)"
        )

    out = q.join(fish.drop(columns=["X_centroid", "Y_centroid"]))
    meta = read_meta(fish_path) | {"quant": [str(p) for p in quant_paths]}
    write_table(out, out_path, meta)
    return out.shape
