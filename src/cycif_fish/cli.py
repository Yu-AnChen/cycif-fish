"""cycif-fish: FISH spot counts per cell for CyCIF + FISH slides.

  cycif-fish run    [project.toml] [--samples A B] [--steps ...] [--KEY VALUE ...]
  cycif-fish status [project.toml] [--samples A B] [--KEY VALUE ...]
  cycif-fish gui    [project.toml]
  cycif-fish count  SPOTS.parquet ... --mask M [M ...] -o FOLDER

Every project-file key is also a flag (--sample-sheet, --registered-image,
--mask, ...), so no file is needed at all; with a file, flags override it (and
its [overrides] and sample sheet).
"""

import argparse
import glob
import pathlib
import sys

from . import __version__, config, pipeline


def _thresh(v):
    return v if v == "default" else float(v)


def parser():
    ap = argparse.ArgumentParser(
        prog="cycif-fish",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"cycif-fish {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cmds = {
        "run": "run every step whose inputs are ready and whose outputs are missing or out of date",
        "status": "show what is done, out of date, ready, or waiting for inputs",
        "gui": "open the GUI",
    }
    c = sub.add_parser(
        "count",
        help="FISH tables from existing spot tables + mask(s); no project file, always runs",
        description="FISH tables, one per mask, from existing spot tables "
        "(spots/*-spots-<probe>.parquet).",
    )
    c.add_argument("spot_tables", nargs="+", metavar="SPOTS.parquet")
    c.add_argument("--mask", nargs="+", required=True, metavar="PATH")
    c.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="FOLDER",
        help="writes <mask name>_fish.<table-format> and a histogram per mask",
    )
    c.add_argument("--table-format", choices=["csv", "parquet"], default="csv")
    for cmd, help in cmds.items():
        p = sub.add_parser(cmd, help=help, description=help)
        p.add_argument("project", nargs="?", help="project .toml file")
        if cmd == "gui":
            continue
        p.add_argument(
            "--samples",
            nargs="+",
            metavar="NAME",
            help="sample names (default: all in the project file or sample sheet)",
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


def load(args, all_samples=False):
    """-> resolved settings, one per sample and segmenter"""
    settings, names, overrides = (
        config.read(args.project) if args.project else ({}, [], {})
    )
    flags = {k: getattr(args, k) for k in config.KEYS if getattr(args, k) is not None}
    if not all_samples:
        names = args.samples or names
    if not names and not (settings | flags).get("sample_sheet"):
        sys.exit(
            "no samples: give a sample sheet (sample_sheet), list them in the "
            "project file (samples = [...]) or pass --samples"
        )
    base = pathlib.Path(args.project).resolve().parent if args.project else None
    return config.jobs(settings, names, overrides, flags, base)


def _expand(paths):  # the Windows shell does not expand wildcards
    return [q for a in paths for q in sorted(glob.glob(a)) or [a]]


def count(args):
    from . import counts

    spot_tables = {
        counts.read_meta(p).get("probe") or pathlib.Path(p).stem.split("-spots-")[-1]: p
        for p in _expand(args.spot_tables)
    }
    out = pathlib.Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    try:
        for m in map(pathlib.Path, _expand(args.mask)):
            k = config.stem(m)
            table = out / f"{k}_fish.{args.table_format}"
            shape = counts.fish_table(
                spot_tables, m, table, out / f"{k}_fish-histogram.pdf"
            )
            print(f"{table}: {shape} (objects, columns)")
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
        jobs = load(args)
    except ValueError as e:  # settings problems: message only, no traceback
        sys.exit(f"error: {e}")
    if args.cmd == "status":
        print(pipeline.status_table(jobs))
        return 0
    print(f"cycif-fish {__version__}")
    failed = pipeline.run(jobs, args.steps, args.force)
    pipeline.write_sheet(load(args, all_samples=True))
    print()
    print(pipeline.status_table(jobs))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
