"""Settings: one flat set of keys, usable as a TOML file, command-line flags, or
both (flags override the file, including its [overrides]).

Which images and masks to use comes either from a sample sheet (mcmicro's
samplesheet_segmented.csv: sample, registered_image, mask, segmenter; optional
fish_image) or from path patterns in the file: values may contain {name} (the
sample name) and glob wildcards, so one line covers every sample;
[overrides.<sample>] tables fix up individual samples."""

import csv
import glob
import os
import pathlib
import re

import tomli
import tomli_w

# key: (default, kind, help) -- the single source for CLI flags and GUI fields
KEYS = {
    "out": (None, "dir", "output folder; one subfolder per sample"),
    "sample_sheet": (
        None,
        "path",
        "CSV, one row per mask: sample, registered_image, mask, segmenter "
        "(mcmicro's samplesheet_segmented.csv) and optionally fish_image",
    ),
    "registered_image": (
        None,
        "path",
        "image registered to the masks; the FISH channels are read from it unless fish_image is set",
    ),
    "fish_image": (
        None,
        "path",
        "optional: image with the FISH channels, if not registered_image (e.g. cycle-2)",
    ),
    "mask": (
        None,
        "paths",
        "label mask(s); one FISH table per mask (mccellpose: {name}_mask.ome.tif {name}_nucleus_mask.ome.tif)",
    ),
    "segmenter": (
        "mccellpose",
        "str",
        "segmentation name; results go to <out>/<sample>/<segmenter>/",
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
SHEET_COLUMNS = ["sample", "registered_image", "mask", "segmenter", "fish_image"]


def read(path):
    """Read a project file -> (settings, sample names, overrides), values as
    written; jobs() resolves relative paths against the file's folder."""
    path = pathlib.Path(path)
    # utf-8-sig: PowerShell 5.1 (Set-Content, Out-File) starts files with a BOM
    cfg = tomli.loads(path.read_text(encoding="utf-8-sig"))
    overrides = cfg.pop("overrides", {})
    slides = cfg.pop("samples", [])
    for where, d in [("", cfg)] + [
        (f"[overrides.{n}] ", d) for n, d in overrides.items()
    ]:
        unknown = set(d) - set(KEYS)
        if unknown:
            raise ValueError(
                f"{path.name}: {where}unknown keys {sorted(unknown)}; known: {list(KEYS)}"
            )
    return cfg, slides, overrides


def read_sheet(path):
    """Sample sheet -> rows {column: value}, empty cells left out. Relative paths
    are relative to the sheet's folder."""
    path = pathlib.Path(path)
    raw = path.read_bytes()
    try:  # Excel writes utf-8 with a BOM, or the Windows code page
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    reader = csv.DictReader(text.splitlines())
    cols = [c.strip() for c in reader.fieldnames or []]
    unknown = set(cols) - set(SHEET_COLUMNS) - {"fish_table"}  # ours, read back
    if unknown or "sample" not in cols:
        raise ValueError(
            f"{path.name}: columns must be {SHEET_COLUMNS[:4]} and optionally "
            f"fish_image; found {cols}"
        )
    rows = []
    for i, r in enumerate(reader, 2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        r.pop("fish_table", None)
        r = {k: v for k, v in r.items() if v}
        if not r:
            continue
        if "sample" not in r or " " in r["sample"]:
            raise ValueError(f"{path.name} row {i}: sample is empty or has spaces")
        for k in ("registered_image", "fish_image", "mask"):
            if k in r:
                r[k] = _rel(r[k], path.parent)
        rows.append(r)
    return rows


def _rel(v, base):
    if isinstance(v, list):
        return [_rel(x, base) for x in v]
    return v if pathlib.Path(v).is_absolute() else str(pathlib.Path(base) / v)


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
    if slides:
        doc["samples"] = list(slides)
    if overrides:
        doc["overrides"] = overrides
    pathlib.Path(path).write_text(tomli_w.dumps(doc), encoding="utf-8")


def resolve_path(value, name):
    """'{name}' -> sample name; wildcards must match exactly one file.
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


def _sheet_groups(rows):
    """sheet rows -> one entry per (sample, segmenter), masks collected in order"""
    groups = {}
    for r in rows:
        key = (r["sample"], r.get("segmenter"))
        g = groups.setdefault(key, {k: v for k, v in r.items() if k != "mask"})
        for k in ("registered_image", "fish_image"):
            if r.get(k) != g.get(k):
                raise ValueError(f"sample sheet: {key[0]} rows have different {k}")
        g.setdefault("mask", [])
        if "mask" in r:
            g["mask"].append(r["mask"])
    return [
        {("name" if k == "sample" else k): v for k, v in g.items() if v}
        for g in groups.values()
    ]


def stem(path):
    """mask file name without .ome.tif / .tif / .tiff: names its FISH table"""
    return re.sub(r"(\.ome)?\.tiff?$", "", pathlib.PurePath(path).name, flags=re.I)


def jobs(settings, names, overrides=None, flags=None, base=None):
    """Fully resolved settings, one per sample and segmenter. Precedence:
    defaults < settings < [overrides.<sample>] < sample sheet row < flags.
    Relative paths in settings/overrides are relative to `base` (the project
    file's folder), in flags to the cwd, in the sheet to the sheet's folder."""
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
    given = settings  # TOML has no null; the GUI leaves out empty fields
    flags = {k: v for k, v in flags.items() if v is not None}
    sheet = (given | flags).get("sample_sheet")
    if sheet:
        rows = _sheet_groups(read_sheet(sheet))
        if names:  # --samples / samples = [...] pick samples from the sheet
            rows = [r for r in rows if r["name"] in names]
    else:
        rows = [{"name": n} for n in names]
    out = []
    for row in rows:
        name = row["name"]
        s = defaults | given | overrides.get(name, {}) | row | flags | {"name": name}
        if not s.get("out"):
            raise ValueError("no output folder: set `out`")
        _check(s, f"{name}: " if name in overrides else "")
        s["patterns"] = {}
        for k in ("registered_image", "fish_image"):
            s[k], s["patterns"][k] = resolve_path(s.get(k), name)
        s["fish_key"] = "fish_image"  # the key the FISH image comes from
        if not s["patterns"]["fish_image"]:  # FISH channels in the registered image
            s["fish_key"] = "registered_image"
            s["fish_image"] = s["registered_image"]
            s["patterns"]["fish_image"] = s["patterns"]["registered_image"]
        v = s.get("mask") or []
        pairs = [resolve_path(x, name) for x in ([v] if isinstance(v, str) else v)]
        s["mask"], s["patterns"]["mask"] = [a for a, _ in pairs], [b for _, b in pairs]
        stems = [stem(p or pat) for p, pat in pairs if p or pat]
        if len(set(stems)) < len(stems):
            raise ValueError(f"{name}: two masks have the same file name {stems}")
        s["out"] = pathlib.Path(s["out"])
        out.append(s)

    # spots are per sample: every segmenter of a sample must use the same image
    images = {}
    for s in out:
        pat = s["patterns"]["fish_image"]
        if images.setdefault(s["name"], pat) != pat:
            raise ValueError(f"{s['name']}: segmenters use different FISH images")
    return out
