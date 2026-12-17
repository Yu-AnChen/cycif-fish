"""Per-cell spot counts (from 02-aggregate.py) and the merged table."""

import functools

import numpy as np
import pandas as pd
import tifffile

from .quant import MORPHOLOGY


def assign_spots(spot_table, labeled_mask, name):
    df = pd.read_parquet(spot_table, engine="pyarrow")
    df["mask_id"] = labeled_mask[tuple(df[["Y", "X"]].values.T)]
    df = df.query("(mask_id > 0) & (channel_intensity > 0)")
    gb = df[["channel_intensity"]].groupby(df["mask_id"])
    out = gb.sum()
    out[f"count_{name}"] = gb.size()
    return out.rename(columns={"channel_intensity": f"sum_peak_int_{name}"})


def count(spot_tables, mask_path, out_path, qc_pdf):
    """spot_tables: {spot_name: parquet}. Index = mask label; cells without
    spots are absent here and filled with 0 in merge()."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mask = tifffile.imread(mask_path)
    dfs = [assign_spots(p, mask, n) for n, p in spot_tables.items()]
    df = (
        functools.reduce(
            lambda l, r: pd.merge(l, r, left_index=True, right_index=True, how="outer"),
            dfs,
        )
        .fillna(0)
        .round(2)
    )
    df.to_parquet(out_path)

    with plt.rc_context({"font.size": 6}):
        df.filter(like="count_").hist(bins=np.linspace(-0.5, 19.5, 21))
        fig = plt.gcf()
        fig.suptitle(f"Spot counts per cell - {mask_path.name}")
        for ax in fig.axes:
            ax.set_xticks(range(21))
        fig.tight_layout()
        fig.savefig(qc_pdf)
        plt.close("all")


def merge(quant1_cell, quant2_cell, counts_nucleus, counts_cell, out_path):
    """One row per CellID: cycle-1 + cycle-2 cell-mask intensities, morphology,
    and FISH counts / summed peak intensity in the nucleus (_nuc) and cell (_cell)."""
    q1 = pd.read_csv(quant1_cell, index_col="CellID")
    q2 = pd.read_csv(quant2_cell, index_col="CellID").drop(columns=list(MORPHOLOGY))
    if not q1.index.equals(q2.index):
        raise ValueError("cycle-1 and cycle-2 quantification have different CellIDs")
    # same marker name in both cycles -> keep both, suffix the cycle-2 one
    q2 = q2.rename(columns={c: f"{c}_cycle2" for c in q2.columns if c in q1.columns})
    fish = [
        pd.read_parquet(counts_nucleus).add_suffix("_nuc"),
        pd.read_parquet(counts_cell).add_suffix("_cell"),
    ]
    fish_cols = [c for f in fish for c in f.columns]
    out = q1.join(q2).join(fish)
    out[fish_cols] = out[fish_cols].fillna(0)
    out.round(2).to_csv(out_path)
    return out.shape
