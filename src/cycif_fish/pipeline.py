"""Steps, output layout, and change detection.

  <out>/<slide>/spots/        mask-independent: Spotiflow spots in the FISH image (GPU)
                              and their QC image (CPU)
  <out>/<slide>/<seg_tag>/    everything that depends on the masks

A step runs when its outputs are missing or when anything it was made from
changed (input file size/mtime, output names, settings; recorded in
.stamps/<step>.json before the step starts). Files are recorded by name, not
full path, so the same outputs reached from Windows and from O2 stay done.
So a replaced mask, a new threshold, or a re-run upstream step re-runs exactly
what depends on it, and a slide whose inputs are not there yet is skipped.
"""

import json
import os
import time
import traceback

STEPS = ["spots", "qc", "fish", "render", "merge"]
STEP_HELP = {
    "spots": "detect FISH spots (GPU)",
    "qc": "spot QC image: DNA, FISH channels, detected spots",
    "fish": "FISH table: spot count + summed peak intensity per object",
    "render": "QC image with objects colored by spot count",
    "merge": "join the FISH table with the existing quantification table(s)",
}
MASK_KEYS = ("nucleus_mask", "cell_mask")


def masks(s):
    """{suffix: mask path}: one mask -> no suffix, both -> _nuc / _cell."""
    given = [k for k in MASK_KEYS if s["patterns"][k]]
    if len(given) == 1:
        return {"": s[given[0]]}
    return {"_nuc": s["nucleus_mask"], "_cell": s["cell_mask"]}


def layout(s):
    root = s["out"] / s["name"]
    spots, seg = root / "spots", root / s["seg_tag"]
    n, fmt = s["name"], s["table_format"]
    return {
        "spot_tables": {
            sn: spots / f"{n}-spots-{sn}.parquet" for sn in s["spot_names"]
        },
        "spot_qc": spots / f"{n}-spots-qc.ome.tif",
        "spot_params": spots / f"{n}-spots-params.json",
        "fish": seg / f"{n}-fish.{fmt}",
        "fish_qc": {sfx: seg / f"{n}-fish-histogram{sfx}.pdf" for sfx in masks(s)},
        "render": seg / f"{n}-spots-qc-counts.ome.tif",
        "merged": seg / f"{n}-merged.{fmt}",
        "stamps": {"spots": spots / ".stamps", "seg": seg / ".stamps"},
    }


def plan(s):
    """step -> (inputs, outputs, settings that affect it, run function).
    Inputs are config keys (files the user provides) or upstream outputs (Paths)."""
    from . import counts, render, spots

    p = layout(s)
    m = masks(s)
    mask_keys = [k for k in MASK_KEYS if s["patterns"][k]] or list(MASK_KEYS)
    spot_keys = ["spot_channels", "spot_names", "prob_thresh", "model"]
    return {
        "spots": (
            ["fish_image"],
            [*p["spot_tables"].values(), p["spot_params"]],
            {k: s[k] for k in spot_keys},
            lambda: spots.detect(
                s["fish_image"],
                p,
                s["spot_channels"],
                s["spot_names"],
                s["prob_thresh"],
                s["model"],
            ),
        ),
        "qc": (
            ["fish_image", *p["spot_tables"].values()],
            [p["spot_qc"]],
            {k: s[k] for k in ["dna_channel", "spot_channels"]},
            lambda: spots.qc_image(
                s["fish_image"],
                p["spot_tables"],
                p["spot_qc"],
                s["dna_channel"],
                s["spot_channels"],
            ),
        ),
        "fish": (
            [*p["spot_tables"].values(), *mask_keys],
            [p["fish"], *p["fish_qc"].values()],
            {},
            lambda: print(
                f"  {counts.fish_table(p['spot_tables'], m, p['fish'], p['fish_qc'])} (objects, columns)"
            ),
        ),
        "render": (
            [p["spot_qc"], *mask_keys, p["fish"]],
            [p["render"]],
            {},
            lambda: render.render(p["spot_qc"], m, p["fish"], p["render"]),
        ),
        "merge": (
            ["quant", p["fish"]],
            [p["merged"]],
            {},
            lambda: print(
                f"  {counts.merge(p['fish'], s['quant'], p['merged'])} (cells, columns)"
            ),
        ),
    }


def _stamp_path(s, step):
    p = layout(s)["stamps"]
    return (p["spots"] if step in ("spots", "qc") else p["seg"]) / f"{step}.json"


def _files(s, inputs):
    out = []
    for f in inputs:
        v = s[f] if isinstance(f, str) else f
        out.extend(v if isinstance(v, list) else [v])
    return out


def _fingerprint(s, inputs, outputs, params):
    root = s["out"] / s["name"]

    def key(f):  # path below <out>/<slide>, else file name: same on every OS
        return f.relative_to(root).as_posix() if f.is_relative_to(root) else f.name

    files = []
    for f in _files(s, inputs):
        st = os.stat(f)
        files.append([key(f), st.st_size, int(st.st_mtime)])
    outs = [key(o) for o in outputs]
    return {"inputs": files, "outputs": outs, "settings": params}


def _read_stamp(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def state(s, step, _plan=None):
    """('done' | 'stale' | 'ready' | 'waiting' | 'off', detail). A step waits for
    files the user provides and for every upstream step it uses to be done."""
    if step == "merge" and not s["patterns"]["quant"]:
        return "off", "no quantification table set (quant)"
    pl = _plan or plan(s)
    inputs, outputs, params, _ = pl[step]
    producer = {o: st for st, (_, outs, _, _) in pl.items() for o in outs}
    missing = []
    for f in inputs:
        if isinstance(f, str):
            vals, pats = s[f], s["patterns"][f]
            if not isinstance(vals, list):
                vals, pats = [vals], [pats]
            for v, pat in zip(vals, pats):
                if v is None or not v.exists():
                    missing.append(f"missing {f} ({pat or 'not set'})")
        elif state(s, producer[f], pl)[0] != "done":
            missing.append(f"needs {producer[f]}")
    if missing:
        return "waiting", "; ".join(dict.fromkeys(missing))
    stamp = _stamp_path(s, step)
    if not all(o.exists() for o in outputs) or not stamp.exists():
        return "ready", ""
    if _read_stamp(stamp) != _fingerprint(s, inputs, outputs, params):
        return "stale", "inputs or settings changed"
    return "done", ""


def run(slides, steps=STEPS, force=False):
    """Run what is ready, skip what is waiting; returns number of failed steps."""
    failed = 0
    for s in slides:
        print(f"== {s['name']}")
        for step in [st for st in STEPS if st in steps]:
            st, detail = state(s, step)
            if st in ("waiting", "off") or (st == "done" and not force):
                print(f"  {step:7} {st}{': ' + detail if detail else ''}")
                continue
            inputs, outputs, params, fn = plan(s)[step]
            print(f"  {step:7} running ({STEP_HELP[step]})")
            for o in outputs:
                o.parent.mkdir(parents=True, exist_ok=True)
            stamp = _stamp_path(s, step)
            stamp.unlink(missing_ok=True)
            # taken before running: an input still being written shows up as stale
            fp = _fingerprint(s, inputs, outputs, params)
            t0 = time.time()
            try:
                fn()
            except Exception:
                failed += 1
                print(traceback.format_exc())
                print(f"  {step:7} FAILED - steps that need its output will wait")
                continue
            stamp.parent.mkdir(parents=True, exist_ok=True)
            tmp = stamp.with_suffix(".tmp")
            tmp.write_text(json.dumps(fp, indent=1))
            os.replace(tmp, stamp)
            print(f"  {step:7} done in {(time.time() - t0) / 60:.1f} min")
    return failed


def status_table(slides):
    rows = [[s["name"], *[state(s, st) for st in STEPS]] for s in slides]
    w = max([len("slide")] + [len(r[0]) for r in rows])
    lines = [f"{'slide':{w}}  " + "  ".join(f"{st:8}" for st in STEPS)]
    notes = []
    for r in rows:
        lines.append(f"{r[0]:{w}}  " + "  ".join(f"{x[0]:8}" for x in r[1:]))
        notes += [
            f"  {r[0]} {st}: {x[1]}"
            for st, x in zip(STEPS, r[1:])
            if x[0] in ("waiting", "stale")
        ]
    return "\n".join(lines + ([""] + notes if notes else []))
