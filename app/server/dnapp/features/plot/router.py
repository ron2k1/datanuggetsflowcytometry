"""GET /runs/{rid}/plot and GET /runs/{rid}/cells (contract section 3.5)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from dnapp.core import run_sources
from dnapp.core.deps import WS, st
from dnapp.core.errors import ApiError
from dnapp.core.package import flow
from dnapp.core.run_cells import cells, sampled_n
from dnapp.core.state import State
from dnapp.core.workspace import Workspace
from dnapp.features.plot.service import flow_plot

router = APIRouter()


def _done_flow_run(s: State, ws: Workspace, rid: str, what: str) -> dict:
    """The record of a done flow run; a legacy workspace's general run is refused, as /compare
    refuses it."""
    rec = s.runs.done(ws, rid)
    if rec["kind"] != "flow":
        raise ApiError("wrong_state", f"{what} are for flow runs.")
    return rec


def _gate_entries(s: State, ws: Workspace, gid: str | None) -> list[dict] | None:
    """The gate's gates.json entries, or None when the gate is gone, not done or unreadable."""
    gate = s.gates.find(ws, gid) if gid else None
    if gate is None or s.gates.status(ws, gate) != "done":
        return None
    try:
        return flow.gate_entries(s.gates.folder(ws, gid))
    except (OSError, ValueError):
        return None


@router.get("/runs/{rid}/plot")
def get_plot(rid: str, request: Request, ws: WS):
    s = st(request)
    rec = _done_flow_run(s, ws, rid, "Plots")
    out = s.runs.folder(ws, rid)
    body = flow_plot(rid, out, s.runs.run_json(ws, rid), rec["settings"])
    # each file's events, from the run's sources.json, or from its gate while it stands (read
    # only for a run made before runs wrote sources.json)
    events = run_sources.events(out, lambda: _gate_entries(s, ws, rec.get("source")))
    for f in body["files"]:
        f["events"] = events.get(f["number"])
    body["warnings"] = body["warnings"] + s.runs.warnings(ws, rec)
    # the n GET /runs/{rid}/cells will send, so the Points switch counts the sample before then
    body["sampled_cells"] = sampled_n(out, s.settings.caps.cells_max_total)
    return s.scrub.obj(body)


@router.get("/runs/{rid}/cells")
def get_cells(rid: str, request: Request, ws: WS):
    s = st(request)
    rec = _done_flow_run(s, ws, rid, "Cells")
    body = cells(
        rid,
        s.runs.folder(ws, rid),
        s.runs.run_json(ws, rid),
        rec["settings"].get("cells_per_file") or 0,
        s.settings.caps.cells_max_total,
    )
    return s.scrub.obj(body)
