"""A gate job's work inside its job worker: the package's gate stage on the chosen FCS uploads."""

from __future__ import annotations

from pathlib import Path

from dnapp.core.config import GATE_SHARE, PROGRESS_START
from dnapp.core.package import flow
from dnapp.core.protocols import Reporter


def _at_once(plan: dict, long: bool = False) -> str:
    """The gate's plan as the job's step line, or as its log line with the files gated."""
    w = plan["at_once"]
    if w == 1:
        return "Gating: one file at a time"
    return f"Gating: {w} of {plan['files']} files at once" if long else f"Gating: {w} files at once"


def gate_work(spec: dict, rep: Reporter, out: Path) -> dict:
    paths = [Path(p) for p in spec["paths"]]
    settings = flow.gate_settings(spec["settings"], len(paths))

    def on_event(ev) -> None:
        rep.log(ev.message)
        if ev.file is None:
            # the gate's first event: the files it reads and gates at once, shown while they run
            rep.log(_at_once(ev.data, long=True))
            rep.progress(PROGRESS_START, ev.stage, _at_once(ev.data))
        else:
            done = ev.file / max(ev.n_files, 1)
            rep.progress(
                PROGRESS_START + GATE_SHARE * done,
                ev.stage,
                f"Gated file {ev.file} of {ev.n_files}",
            )
        rep.check()

    out.mkdir(parents=True)
    # rep.check is also asked before each file starts and, with files at once, while the stage
    # waits for its next file, so a cancel takes once the files running finish, not at the next
    # event. A job queued before gates ran files at once has no n_jobs or jobs_at_once: one file
    # at a time, as it was queued to run
    flow.gate_stage(
        paths,
        out,
        settings,
        on_event=on_event,
        n_jobs=spec.get("n_jobs", 1),
        check=rep.check,
        jobs_at_once=spec.get("jobs_at_once", 1),
    )
    return {}
