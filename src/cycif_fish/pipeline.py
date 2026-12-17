"""Steps, output layout, and change detection.

  <out>/<slide>/spots/        mask-independent: Spotiflow spots on cycle-2 (GPU)
  <out>/<slide>/<seg_tag>/    everything that depends on the masks

A step runs when its outputs are missing or when anything it was made from
changed (input file size/mtime or settings, recorded in .stamps/<step>.json).
So a replaced mask, a new threshold, or a re-run upstream step re-runs exactly
what depends on it, and a slide whose inputs are not there yet is skipped.
"""

import json
import os
import time
import traceback

STEPS = ["spots", "quant1", "quant2", "counts", "render", "merge"]
STEP_HELP = {
    "spots": "detect FISH spots in cycle-2 (GPU)",
    "quant1": "cycle-1 mean intensities per cell + nucleus",
    "quant2": "cycle-2 mean intensities per cell + nucleus",
    "counts": "spot counts per nucleus and per cell",
    "render": "QC image with cells colored by spot count",
    "merge": "one table per slide: quant + counts",
}


def layout(s):
    root = s["out"] / s["name"]
    spots, seg = root / "spots", root / s["seg_tag"]
    n = s["name"]
    return {
        "spot_tables": {
            sn: spots / f"{n}-spots-{sn}.parquet" for sn in s["spot_names"]
        },
        "spot_mask": spots / f"{n}-spots.ome.tif",
        "spot_qc": spots / f"{n}-spots-qc.ome.tif",
        "spot_params": spots / f"{n}-spots-params.json",
        "quant1": {
            k: seg / "quant" / f"{n}-cycle-1-{k}.csv" for k in ("cell", "nucleus")
        },
        "quant2": {
            k: seg / "quant" / f"{n}-cycle-2-{k}.csv" for k in ("cell", "nucleus")
        },
        "counts": {
            k: seg / "counts" / f"{n}-counts-{k}.parquet" for k in ("nucleus", "cell")
        },
        "counts_qc": {
            k: seg / "counts" / f"{n}-counts-{k}-histogram.pdf"
            for k in ("nucleus", "cell")
        },
        "render": seg / f"{n}-spots-qc-counts.ome.tif",
        "merged": seg / f"{n}-{s['seg_tag']}-merged.csv",
        "stamps": {"spots": spots / ".stamps", "seg": seg / ".stamps"},
    }


def plan(s):
    """step -> (inputs, outputs, settings that affect it, run function).
    Inputs are config keys (files the user provides) or upstream outputs (Paths)."""
    from . import counts, quant, render, spots

    p = layout(s)
    masks = {"cell": s["cell_mask"], "nucleus": s["nucleus_mask"]}
    spot_keys = ["dna_channel", "spot_channels", "spot_names", "prob_thresh", "model"]
    return {
        "spots": (
            ["cycle2"],
            [
                *p["spot_tables"].values(),
                p["spot_mask"],
                p["spot_qc"],
                p["spot_params"],
            ],
            {k: s[k] for k in spot_keys},
            lambda: spots.detect(
                s["cycle2"],
                p,
                s["spot_channels"],
                s["spot_names"],
                s["dna_channel"],
                s["prob_thresh"],
                s["model"],
            ),
        ),
        "quant1": (
            [
                "cycle1",
                "cell_mask",
                "nucleus_mask",
                *(["markers1"] if s["patterns"]["markers1"] else []),
            ],
            list(p["quant1"].values()),
            {},
            lambda: quant.quantify(s["cycle1"], masks, p["quant1"], s["markers1"]),
        ),
        "quant2": (
            [
                "cycle2",
                "cell_mask",
                "nucleus_mask",
                *(["markers2"] if s["patterns"]["markers2"] else []),
            ],
            list(p["quant2"].values()),
            {},
            lambda: quant.quantify(s["cycle2"], masks, p["quant2"], s["markers2"]),
        ),
        "counts": (
            [*p["spot_tables"].values(), "cell_mask", "nucleus_mask"],
            [*p["counts"].values(), *p["counts_qc"].values()],
            {},
            lambda: [
                counts.count(
                    p["spot_tables"], masks[k], p["counts"][k], p["counts_qc"][k]
                )
                for k in ("nucleus", "cell")
            ],
        ),
        "render": (
            [p["spot_qc"], "cell_mask", "nucleus_mask", *p["counts"].values()],
            [p["render"]],
            {},
            lambda: render.render(
                p["spot_qc"],
                {"_nuc": masks["nucleus"], "_cell": masks["cell"]},
                {"_nuc": p["counts"]["nucleus"], "_cell": p["counts"]["cell"]},
                p["render"],
            ),
        ),
        "merge": (
            [p["quant1"]["cell"], p["quant2"]["cell"], *p["counts"].values()],
            [p["merged"]],
            {},
            lambda: print(
                f"  {counts.merge(p['quant1']['cell'], p['quant2']['cell'], p['counts']['nucleus'], p['counts']['cell'], p['merged'])} (cells, columns)"
            ),
        ),
    }


def _stamp_path(s, step):
    p = layout(s)["stamps"]
    return (p["spots"] if step == "spots" else p["seg"]) / f"{step}.json"


def _files(s, inputs):
    return [s[f] if isinstance(f, str) else f for f in inputs]


def _fingerprint(s, inputs, params):
    files = {}
    for f in _files(s, inputs):
        st = os.stat(f)
        files[str(f)] = [st.st_size, st.st_mtime_ns]
    return {"inputs": files, "settings": params}


def state(s, step, _plan=None):
    """('done' | 'stale' | 'ready' | 'waiting', detail). A step waits for files
    the user provides and for every upstream step it uses to be done."""
    pl = _plan or plan(s)
    inputs, outputs, params, _ = pl[step]
    producer = {o: st for st, (_, outs, _, _) in pl.items() for o in outs}
    missing = []
    for f in inputs:
        if isinstance(f, str):
            if s[f] is None or not s[f].exists():
                missing.append(f"missing {f} ({s['patterns'][f] or 'not set'})")
        elif state(s, producer[f], pl)[0] != "done":
            missing.append(f"needs {producer[f]}")
    if missing:
        return "waiting", "; ".join(dict.fromkeys(missing))
    stamp = _stamp_path(s, step)
    if not all(o.exists() for o in outputs) or not stamp.exists():
        return "ready", ""
    if json.loads(stamp.read_text()) != _fingerprint(s, inputs, params):
        return "stale", "inputs or settings changed"
    return "done", ""


def run(slides, steps=STEPS, force=False, log=print):
    """Run what is ready, skip what is waiting; returns number of failed steps."""
    failed = 0
    for s in slides:
        log(f"== {s['name']}")
        for step in [st for st in STEPS if st in steps]:
            st, detail = state(s, step)
            if st == "waiting" or (st == "done" and not force):
                log(f"  {step:7} {st}{': ' + detail if detail else ''}")
                continue
            inputs, outputs, params, fn = plan(s)[step]
            log(f"  {step:7} running ({STEP_HELP[step]})")
            for o in outputs:
                o.parent.mkdir(parents=True, exist_ok=True)
            stamp = _stamp_path(s, step)
            stamp.unlink(missing_ok=True)
            t0 = time.time()
            try:
                fn()
            except Exception:
                failed += 1
                log(traceback.format_exc())
                log(f"  {step:7} FAILED - steps that need its output will wait")
                continue
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.write_text(json.dumps(_fingerprint(s, inputs, params), indent=1))
            log(f"  {step:7} done in {(time.time() - t0) / 60:.1f} min")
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
