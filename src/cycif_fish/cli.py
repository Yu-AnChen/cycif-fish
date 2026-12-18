"""cycif-fish: FISH spot counts per cell for CyCIF + FISH slides.

  cycif-fish run    [project.toml] [--slides A B] [--steps ...] [--KEY VALUE ...]
  cycif-fish status [project.toml] [--slides A B] [--KEY VALUE ...]
  cycif-fish gui    [project.toml]
  cycif-fish count  SPOTS.parquet ... --cell-mask M [--nucleus-mask M] [--quant T ...] -o fish.csv

Every project-file key is also a flag (--fish-image, --nucleus-mask, ...), so a
single slide needs no file at all; with a file, flags override it (and its
[overrides]).
"""

import argparse
import glob
import pathlib
import sys

from . import config, pipeline


def _thresh(v):
    return v if v == "default" else float(v)


def parser():
    ap = argparse.ArgumentParser(
        prog="cycif-fish",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    cmds = {
        "run": "run every step whose inputs are ready and whose outputs are missing or out of date",
        "status": "show what is done, out of date, ready, or waiting for inputs",
        "gui": "open the GUI",
    }
    c = sub.add_parser(
        "count",
        help="FISH table from existing spot tables + mask(s); no project file, always runs",
        description="FISH table from existing spot tables (spots/*-spots-<probe>.parquet) "
        "and mask(s), optionally merged with quantification table(s).",
    )
    c.add_argument("spot_tables", nargs="+", metavar="SPOTS.parquet")
    c.add_argument("--nucleus-mask", metavar="PATH")
    c.add_argument("--cell-mask", metavar="PATH")
    c.add_argument("--quant", nargs="+", metavar="PATH", help="table(s) to merge with")
    c.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="PATH",
        help="FISH table, .csv or .parquet; histograms and the merged table "
        "(<name>-merged.<ext>) go next to it",
    )
    for cmd, help in cmds.items():
        p = sub.add_parser(cmd, help=help, description=help)
        p.add_argument("project", nargs="?", help="project .toml file")
        if cmd == "gui":
            continue
        p.add_argument(
            "--slides",
            nargs="+",
            metavar="NAME",
            help="slide names (default: all in the project file)",
        )
        if cmd == "run":
            p.add_argument(
                "--steps",
                nargs="+",
                choices=pipeline.STEPS,
                default=pipeline.STEPS,
                help="steps to consider (default: all); e.g. O2 GPU job: --steps spots",
            )
            p.add_argument(
                "--force",
                action="store_true",
                help="re-run the selected steps even if up to date",
            )
        g = p.add_argument_group("settings (same keys as the project file)")
        for key, (default, kind, help) in config.KEYS.items():
            kw = {
                "ints": dict(nargs="+", type=int),
                "strs": dict(nargs="+"),
                "paths": dict(nargs="+"),
                "threshs": dict(nargs="+", type=_thresh),
                "int": dict(type=int),
            }.get(kind, {})
            g.add_argument(
                f"--{key.replace('_', '-')}",
                dest=key,
                default=None,
                metavar=kind.upper().rstrip("S"),
                help=f"{help} [default: {default}]",
                **kw,
            )
    return ap


def load(args):
    """-> resolved per-slide settings"""
    settings, names, overrides = (
        config.read(args.project) if args.project else ({}, [], {})
    )
    names = args.slides or names
    if not names:
        sys.exit(
            "no slides: list them in the project file (slides = [...]) or pass --slides"
        )
    flags = {k: getattr(args, k) for k in config.KEYS}
    base = pathlib.Path(args.project).resolve().parent if args.project else None
    return config.slides(settings, names, overrides, flags, base)


def count(args):
    from . import counts

    given = {
        sfx: pathlib.Path(v)
        for sfx, v in [("_nuc", args.nucleus_mask), ("_cell", args.cell_mask)]
        if v
    }
    if not given:
        sys.exit("error: give --nucleus-mask and/or --cell-mask")
    masks = {"": [*given.values()][0]} if len(given) == 1 else given
    spot_tables = {
        counts.read_meta(p).get("probe") or pathlib.Path(p).stem.split("-spots-")[-1]: p
        # the Windows shell does not expand wildcards
        for p in [q for a in args.spot_tables for q in sorted(glob.glob(a)) or [a]]
    }
    out = pathlib.Path(args.output)
    pdfs = {sfx: out.with_name(f"{out.stem}-histogram{sfx}.pdf") for sfx in masks}
    try:
        print(
            f"{out}: {counts.fish_table(spot_tables, masks, out, pdfs)} (objects, columns)"
        )
        if args.quant:
            merged = out.with_name(f"{out.stem}-merged{out.suffix}")
            print(f"{merged}: {counts.merge(out, args.quant, merged)} (cells, columns)")
    except ValueError as e:
        sys.exit(f"error: {e}")
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cmd == "count":
        return count(args)
    if args.cmd == "gui":
        from .gui import main as gui

        return gui(args.project)

    try:
        slides = load(args)
    except ValueError as e:  # settings problems: message only, no traceback
        sys.exit(f"error: {e}")
    if args.cmd == "status":
        print(pipeline.status_table(slides))
        return 0
    failed = pipeline.run(slides, args.steps, args.force)
    print()
    print(pipeline.status_table(slides))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
