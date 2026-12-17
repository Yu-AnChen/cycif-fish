"""cycif-fish: FISH spot counts per cell for CyCIF + FISH slides.

  cycif-fish run    [project.toml] [--slides A B] [--steps ...] [--KEY VALUE ...]
  cycif-fish status [project.toml] [--slides A B] [--KEY VALUE ...]
  cycif-fish init   project.toml   [--slides A B] [--KEY VALUE ...]
  cycif-fish gui    [project.toml]

Every project-file key is also a flag (--fish-image, --nucleus-mask, ...), so a
single slide needs no file at all; with a file, flags override it.
"""

import argparse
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
        "init": "write a project file from the defaults + given flags",
        "gui": "open the GUI",
    }
    for cmd, help in cmds.items():
        p = sub.add_parser(cmd, help=help, description=help)
        p.add_argument(
            "project", nargs="?" if cmd != "init" else None, help="project .toml file"
        )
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
    settings, names, overrides = (
        config.read(args.project) if args.project else ({}, [], {})
    )
    settings |= {
        k: getattr(args, k) for k in config.KEYS if getattr(args, k) is not None
    }
    names = args.slides or names
    return settings, names, overrides


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cmd == "gui":
        from .gui import main as gui

        return gui(args.project)

    settings, names, overrides = load(args)
    if args.cmd == "init":
        full = {k: d for k, (d, _, _) in config.KEYS.items()} | settings
        config.write(args.project, full, names, overrides)
        print(f"wrote {args.project}")
        return 0
    if not names:
        sys.exit(
            "no slides: list them in the project file (slides = [...]) or pass --slides"
        )
    slides = config.slides(settings, names, overrides)
    if args.cmd == "status":
        print(pipeline.status_table(slides))
        return 0
    failed = pipeline.run(slides, args.steps, args.force)
    print()
    print(pipeline.status_table(slides))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
