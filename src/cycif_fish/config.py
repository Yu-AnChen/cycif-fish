"""Settings: one flat set of keys, usable as a TOML file, command-line flags, or
both (flags override the file, including its [overrides]). Path values may contain {name} (the slide name)
and glob wildcards, so one line covers every slide; [overrides.<slide>] tables
fix up individual slides."""

import glob
import os
import pathlib

import tomli
import tomli_w

# key: (default, kind, help) -- the single source for CLI flags and GUI fields
KEYS = {
    "out": (None, "dir", "output folder; one subfolder per slide"),
    "fish_image": (
        None,
        "path",
        "image with the FISH channels, registered to the masks (e.g. cycle-2)",
    ),
    "nucleus_mask": (
        None,
        "path",
        "nucleus label mask (mccellpose: {name}_nucleus_mask.ome.tif)",
    ),
    "cell_mask": (
        None,
        "path",
        "cell label mask, same IDs as the nucleus mask (mccellpose: {name}_mask.ome.tif); give one or both masks",
    ),
    "seg_tag": (
        "mccellpose",
        "str",
        "segmentation version; results go to <out>/<slide>/<seg_tag>/",
    ),
    "quant": (
        None,
        "paths",
        "optional: existing quantification table(s), csv or parquet, made with the same masks; merged with the FISH table on CellID",
    ),
    "table_format": ("csv", "str", "output table format: csv or parquet"),
    "dna_channel": (0, "int", "DNA channel in the FISH image, 0-based (QC image only)"),
    "spot_channels": ([2, 3, 5], "ints", "FISH channels in the FISH image, 0-based"),
    "spot_names": (
        ["CEP12", "MDM2", "CDK4"],
        "strs",
        "names of the FISH channels, same order",
    ),
    "prob_thresh": (
        ["default", 0.4, 0.4],
        "threshs",
        "Spotiflow probability threshold per FISH channel; 'default' = model default",
    ),
    "model": ("hybiss", "str", "Spotiflow pretrained model"),
}
PATH_KEYS = [k for k, (_, kind, _) in KEYS.items() if kind in ("dir", "path", "paths")]


def read(path):
    """Read a project file -> (settings, slide names, overrides), values as
    written; slides() resolves relative paths against the file's folder."""
    path = pathlib.Path(path)
    with open(path, "rb") as f:
        cfg = tomli.load(f)
    overrides = cfg.pop("overrides", {})
    slides = cfg.pop("slides", [])
    for where, d in [("", cfg)] + [
        (f"[overrides.{n}] ", d) for n, d in overrides.items()
    ]:
        unknown = set(d) - set(KEYS)
        if unknown:
            raise ValueError(
                f"{path.name}: {where}unknown keys {sorted(unknown)}; known: {list(KEYS)}"
            )
    return cfg, slides, overrides


def _rel(v, base):
    if isinstance(v, list):
        return [_rel(x, base) for x in v]
    return v if pathlib.Path(v).is_absolute() else str(base / v)


def rebase(d, old, new):
    """Relative path values of d, made relative to folder `new` instead of `old`
    (absolute when that is not possible, e.g. another drive)."""

    def one(v):
        if isinstance(v, list):
            return [one(x) for x in v]
        if pathlib.Path(v).is_absolute():
            return v
        try:
            return pathlib.Path(os.path.relpath(pathlib.Path(old) / v, new)).as_posix()
        except ValueError:
            return (pathlib.Path(old) / v).as_posix()

    return {k: (one(v) if k in PATH_KEYS and v else v) for k, v in d.items()}


def write(path, settings, slides, overrides=None):
    doc = {k: v for k, v in settings.items() if v is not None}
    doc["slides"] = list(slides)
    if overrides:
        doc["overrides"] = overrides
    pathlib.Path(path).write_text(tomli_w.dumps(doc))


def resolve_path(value, name):
    """'{name}' -> slide name; wildcards must match exactly one file.
    Returns (path, or None if not there yet, and the pattern for messages)."""
    if not value:
        return None, None
    pattern = value.replace("{name}", name)
    if any(c in pattern for c in "*?["):
        hits = sorted(glob.glob(pattern))
        if len(hits) > 1:
            return None, f"{pattern} matches {len(hits)} files, needs exactly one"
        return (pathlib.Path(hits[0]) if hits else None), pattern
    return pathlib.Path(pattern), pattern


def _check(s, where):
    n = len(s["spot_channels"])
    if len(s["spot_names"]) != n or len(s["prob_thresh"]) != n:
        raise ValueError(
            f"{where}spot_channels, spot_names and prob_thresh need one entry per FISH channel"
        )
    if s["table_format"] not in ("csv", "parquet"):
        raise ValueError(
            f"{where}table_format must be csv or parquet, not {s['table_format']!r}"
        )


def slides(settings, names, overrides=None, flags=None, base=None):
    """Fully resolved per-slide settings. Precedence: defaults < settings <
    [overrides.<slide>] < flags. Relative paths in settings/overrides are
    relative to `base` (the project file's folder), in flags to the cwd."""
    overrides, flags = overrides or {}, flags or {}
    if base is not None:
        settings = {
            k: _rel(v, base) if k in PATH_KEYS and v else v for k, v in settings.items()
        }
        overrides = {
            n: {k: _rel(v, base) if k in PATH_KEYS and v else v for k, v in d.items()}
            for n, d in overrides.items()
        }
    defaults = {k: d for k, (d, _, _) in KEYS.items()}
    given = {k: v for k, v in settings.items() if v is not None}
    flags = {k: v for k, v in flags.items() if v is not None}
    out = []
    for name in names:
        s = defaults | given | overrides.get(name, {}) | flags | {"name": name}
        if not s.get("out"):
            raise ValueError("no output folder: set `out`")
        _check(s, f"{name}: " if name in overrides else "")
        s["patterns"] = {}
        for k in PATH_KEYS:
            if k == "quant":
                v = s.get(k) or []
                pairs = [
                    resolve_path(x, name) for x in ([v] if isinstance(v, str) else v)
                ]
                s[k], s["patterns"][k] = [a for a, _ in pairs], [b for _, b in pairs]
            elif k != "out":
                s[k], s["patterns"][k] = resolve_path(s.get(k), name)
        s["out"] = pathlib.Path(s["out"])
        out.append(s)
    return out
