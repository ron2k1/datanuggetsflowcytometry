"""A flow run's work inside its job worker: the package's cluster stage on a done gate, with the
run folder's record keeping around it."""

from __future__ import annotations

import shutil
from pathlib import Path

from dnapp.core import run_sources
from dnapp.core.config import FLOW_FIGURES, FLOW_RECORD, FLOW_STEPS, PROGRESS_START
from dnapp.core.package import flow
from dnapp.core.protocols import Reporter

# the job's step line for each stage event but "nuggets", which says how many files run at once
# then names each file, and "tsne", which gives its nuggets and dims
STEP_MESSAGES = {
    "select": "Selected cells",
    "transform": "Transformed the channels",
    "scale": "Scaled the channels",
    "cluster": "Clustered",
    "figures": "Drawing the figures",
}


def _at_once(plan: dict, long: bool = False) -> str:
    """The nuggets pass's plan as the job's step line, or as its log line with each file's jobs."""
    w, n = plan["at_once"], plan["n_jobs"]
    if w == 1:
        return "Nuggets: one file at a time"
    if not long:
        return f"Nuggets: {w} files at once"
    return f"Nuggets: {w} of {plan['files']} files at once, {n} job{'' if n == 1 else 's'} each"


def flow_work(spec: dict, rep: Reporter, out: Path) -> dict:
    gates = Path(spec["gates"])
    folder = flow.load_gates(gates)
    settings = flow.cluster_settings(spec["settings"])
    flow.start_run(out)
    if "uploads" in spec:  # a job queued before runs recorded their files has no uploads
        run_sources.write(out, spec["gate_id"], flow.gate_entries(gates), spec["uploads"])
    for name in spec["gate_figures"]:
        shutil.copyfile(gates / name, out / name)

    def on_event(ev) -> None:
        # a per-file "channels", "cofactor" or "scale" event's message is empty, and logs
        # nothing, as do "tsne" and "figures"; the "transform" event's gives the rule and a line
        # per channel with its cofactor. Each event is a cancel point, so the t-SNE fits and the
        # figures each start with one
        rep.log(ev.message)
        if ev.stage == "nuggets" and ev.file is None:
            # the pass's first: the files it makes nuggets of at once, shown while they run
            p, msg = FLOW_STEPS["nuggets_from"], _at_once(ev.data)
            rep.log(_at_once(ev.data, long=True))
        elif ev.stage == "nuggets":
            lo, hi = FLOW_STEPS["nuggets_from"], FLOW_STEPS["nuggets_to"]
            p = lo + (hi - lo) * (ev.file or 0) / max(ev.n_files, 1)
            msg = f"Nuggets for file {ev.file} of {ev.n_files}"
        elif ev.stage == "channels" and ev.file:
            lo, hi = PROGRESS_START, FLOW_STEPS["select"]
            p = lo + (hi - lo) * ev.file / max(ev.n_files, 1)
            msg = f"Channels: read file {ev.file} of {ev.n_files}"
        elif ev.stage == "cofactor" and ev.file:
            lo, hi = FLOW_STEPS["select"], FLOW_STEPS["cofactor"]
            p = lo + (hi - lo) * ev.file / max(ev.n_files, 1)
            msg = f"Cofactor: read file {ev.file} of {ev.n_files}"
        elif ev.stage == "scale" and ev.file:
            lo, hi = FLOW_STEPS["transform"], FLOW_STEPS["scale"]
            p = lo + (hi - lo) * ev.file / max(ev.n_files, 1)
            msg = f"Scaling: read file {ev.file} of {ev.n_files}"
        elif ev.stage == "tsne":
            p = FLOW_STEPS["tsne_3d" if ev.data["dims"] == 3 else "cluster"]
            msg = f"t-SNE of {ev.data['nuggets']:,} nuggets in {ev.data['dims']}D"
        else:
            p = FLOW_STEPS.get(ev.stage, rep.p)
            msg = STEP_MESSAGES.get(ev.stage, ev.stage)
        rep.progress(p, ev.stage, msg)
        rep.check()

    chosen = [list(p) for p in spec["pops"]]
    # rep.check is also asked before each file a pass reads and, with files at once (not in
    # trial, one file at a time), while it waits for its next file, so a cancel takes once the
    # files running finish (bounded by the longest create_dn running), not at the next event
    # the server runs up to jobs_at_once jobs at once, each with its part of the memory share
    result = flow.cluster_stage(
        folder.samples,
        chosen,
        out,
        settings,
        on_event=on_event,
        check=rep.check,
        jobs_at_once=spec.get("jobs_at_once", 1),
    )
    rep.progress(FLOW_FIGURES, "figures", "Drew the figures")
    rep.check()
    # run.json's transform gets the cofactors the stage used and how they were chosen: auto's
    # one per channel, with each one's share of cells below 0 and their SD, or the number set;
    # its clustering block, from the pool, says how the nuggets were clustered and gives the R
    # calls that rebuild them
    flow.write_run(
        out,
        gates,
        settings,
        chosen,
        result.channels,
        result.labels,
        scaling=result.pool.scaling,
        cofactor=result.cofactor,
        pool=result.pool,
    )
    rep.progress(FLOW_RECORD, "record", "Saved the run record")
    flow.finish_run(out)
    return {"k": int(result.pool.k)}
