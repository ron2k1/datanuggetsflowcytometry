"""A report job's work inside its job worker: the run's nuggets and sampled cells read as the box
plots tab reads them (the plot and cells payloads' own functions), the numbers of each comparison
(numbers.py), then the PDF (pdf.py), written to a part file and renamed, and report.json beside
it. run_job removes the report's folder when the job fails or is cancelled."""

from __future__ import annotations

import os
from pathlib import Path

from dnapp.core.config import REPORT_NUMBERS, REPORT_PART, REPORT_PDF, REPORT_STEPS
from dnapp.core.errors import Scrubber
from dnapp.core.payload import ints, read_json, short
from dnapp.core.protocols import Reporter
from dnapp.core.run_cells import cells
from dnapp.core.run_outputs import (
    clusters,
    flow_groups,
    flow_nuggets,
    flow_transform,
    group_order,
    kept_files,
)
from dnapp.core.workspace import write_json


def run_data(run: Path, record: dict, settings: dict) -> dict:
    """What the box plots tab reads from GET /runs/{rid}/plot, from the same functions: the
    columns, transform, clusters, nuggets (file, cluster, exact weight), files and groups."""
    labels = list(record.get("labels", []))
    nug = flow_nuggets(run)
    kept = kept_files(run)
    groups = flow_groups(run, settings)
    return {
        "columns": labels,
        "short_columns": [short(c) for c in labels],
        "transform": flow_transform(record),
        "clusters": clusters(run),
        "nuggets": {
            "file": ints(nug["file_number"]),
            "cluster": ints(nug["cluster"]),
            "weight": nug["weight"].to_numpy(dtype=float).tolist(),
        },
        "files": [{"number": n, "name": name, "group": groups.get(n)} for n, name in kept],
        "groups": group_order(groups, [n for n, _ in kept]),
    }


def report_work(spec: dict, rep: Reporter, out: Path) -> dict:
    from dnapp.features.report import numbers, pdf  # matplotlib loads in the worker only

    scrub = Scrubber(spec["roots"])
    run = Path(spec["run_dir"])
    record = scrub.obj(read_json(run / "run.json"))
    settings = spec["run"]["settings"]
    data = run_data(run, record, settings)
    sampled = None
    cpf = settings.get("cells_per_file") or 0
    if cpf and (run / "cells.csv").is_file():
        sampled = cells(spec["run"]["id"], run, record, cpf, spec["cap_total"])
    rep.progress(REPORT_STEPS["read"], "read", "Read the run's nuggets and sampled cells")
    rep.check()
    n = len(spec["comparisons"])
    steps = list(REPORT_STEPS)

    def step(stage: str, done: int, of: int, message: str) -> None:
        """Checks for a cancel, then moves the bar done/of of the way through stage."""
        rep.check()
        lo, hi = REPORT_STEPS[steps[steps.index(stage) - 1]], REPORT_STEPS[stage]
        rep.progress(lo + (hi - lo) * done / of, stage, message)

    def compared(i: int) -> None:
        step("compare", i + 1, n, f"Compared {i + 1} of {n}")

    def placed(i: int, of: int) -> None:
        step("layout", i + 1, of, f"Laid out comparison {i + 1} of {of}")

    def drawn(k: int, pages: int) -> None:
        step("draw", k + 1, pages, f"Drew page {k + 1} of {pages}")

    body = scrub.obj(numbers.build(spec, record, data, sampled, compared))
    out.mkdir(parents=True)
    part = out / (REPORT_PDF + REPORT_PART)
    meta = {
        "Title": body["cover"]["title"],
        "Creator": f"datanuggets-flow {spec['versions']['package']}, app {spec['versions']['app']}",
        "Subject": f"Run {spec['run']['id']}, report {spec['pid']}",
    }
    laid = pdf.draw(body, part, meta, drawn, placed)
    rep.progress(REPORT_STEPS["write"], "write", "Wrote the PDF")
    os.replace(part, out / REPORT_PDF)
    body |= laid
    write_json(out / REPORT_NUMBERS, body)
    size = (out / REPORT_PDF).stat().st_size
    rep.log(f"Report {spec['pid']}: {laid['pages']} pages, {size:,} bytes")
    return {"pages": laid["pages"], "bytes": size}
