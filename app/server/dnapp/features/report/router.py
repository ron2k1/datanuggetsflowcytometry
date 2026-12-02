"""POST and GET /runs/{rid}/reports, GET and DELETE /runs/{rid}/reports/{pid}, and GET
/runs/{rid}/reports/{pid}/report.pdf (contract section 3.8). A report is a job: the request is
checked here against the run and the caps, the gate's numbers the cover prints are copied into
the job's spec (a gate deleted later leaves the report whole), and the worker does the rest."""

from __future__ import annotations

import re
import unicodedata

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from dnapp.core.config import REPORT_TITLE_MAX
from dnapp.core.deps import WS, check_job_room, own, st
from dnapp.core.errors import ApiError
from dnapp.core.http import attachment
from dnapp.core.limits import check_max
from dnapp.core.package.runtime import package_version
from dnapp.core.run_outputs import clusters
from dnapp.core.state import State
from dnapp.core.workspace import Workspace
from dnapp.features.report.schemas import ReportRequest
from dnapp.features.report.service import KIND, Reports

router = APIRouter()
REPORTS = "/runs/{rid}/reports"
LONE = re.compile(r"[\ud800-\udfff]")  # half a surrogate pair: UTF-8 cannot encode it
NOT_TEXT = ("Cc", "Cf", "Cs", "Co", "Cn")  # controls, format marks, surrogates, private, unassigned


def service(request: Request) -> Reports:
    return own(request, KIND, Reports)


def _bad(message: str, param: str = "comparisons") -> ApiError:
    return ApiError("invalid_setting", message, param)


def checked_title(title: str | None) -> str | None:
    """The title as the report keeps it: None when absent or blank; 422 past REPORT_TITLE_MAX
    characters (counted before the strip, so what is checked is what was sent) or for a
    character that is not text: a line break, a control, a format mark or a lone surrogate."""
    if title is None:
        return None
    if len(title) > REPORT_TITLE_MAX:
        raise _bad(f"The title has {len(title)} characters; at most {REPORT_TITLE_MAX}.", "title")
    if LONE.search(title) or any(unicodedata.category(c) in NOT_TEXT for c in title):
        raise _bad("The title can hold letters, numbers, spaces and punctuation only.", "title")
    return title.strip() or None


def _side(name: str, i: int, side: list[int], held: set[int]) -> list[int]:
    if not side:
        raise _bad(f"Comparison {i}: choose at least one cluster for {name}.")
    if len(set(side)) != len(side):
        raise _bad(f"Comparison {i}: {name} names a cluster twice.")
    gone = sorted(c for c in side if c not in held)
    if gone:
        k = max(held)
        raise _bad(f"Comparison {i}: cluster {gone[0]} is not in this run (clusters 1 to {k}).")
    return sorted(side)


def checked_comparisons(body: ReportRequest, s: State, held: set[int]) -> list[dict]:
    """Each comparison with its sides sorted; 422 naming the first that is not one: no
    comparisons or more than the cap, an empty or repeated side, a cluster the run lacks, A and
    B sharing a cluster, an empty rest, or the same comparison twice."""
    if not body.comparisons:
        raise _bad("Add at least one comparison.")
    check_max("comparisons", len(body.comparisons), s.settings.caps.report_comparisons_max)
    out, seen = [], set()
    for i, c in enumerate(body.comparisons, 1):
        a = _side("A", i, c.a, held)
        if c.b == "rest":
            if len(a) == len(held):
                raise _bad(f"Comparison {i}: A holds every cluster, so the rest is empty.")
            b = "rest"
        else:
            b = _side("B", i, c.b, held)
            if set(a) & set(b):
                raise _bad(f"Comparison {i}: a cluster cannot be on both sides.")
        key = (tuple(a), b if b == "rest" else tuple(b))
        if key in seen:
            raise _bad(f"Comparison {i} repeats an earlier one.")
        seen.add(key)
        out.append({"a": a, "b": b})
    return out


def _gate(s: State, ws: Workspace, gid: str | None) -> dict | None:
    """What the cover prints of the run's gate, copied now: its settings, per file the events
    and the populations' events, and the first file's channels ($PnN and $PnS), which name a
    channel the run left out or filtered as the app does. None when the gate is gone or not
    done."""
    gate = s.gates.find(ws, gid) if gid else None
    if gate is None or s.gates.status(ws, gate) != "done":
        return None
    held = s.gates.files(ws, gate)
    files = [
        {
            "number": f["number"],
            "name": f["name"],
            "n_events": f["n_events"],
            "populations": [{"pop": p["pop"], "events": p["events"]} for p in f["populations"]],
        }
        for f in held
    ]
    channels = held[0]["channels"] if held else []
    return {"id": gid, "settings": gate["settings"], "files": files, "channels": channels}


@router.post(REPORTS, status_code=202)
def post_report(rid: str, body: ReportRequest, request: Request, ws: WS):
    s, reports = st(request), service(request)
    rec = s.runs.done(ws, rid)
    if rec["kind"] != "flow":
        raise ApiError("wrong_state", "Reports are for flow runs.")
    title = checked_title(body.title)
    held = {c["cluster"] for c in clusters(s.runs.folder(ws, rid))}
    comparisons = checked_comparisons(body, s, held)
    asked = {"title": title, "comparisons": comparisons}

    def spec() -> dict:  # under ws.lock: the run is still there and the gate is read once
        run = s.runs.done(ws, rid)
        return {
            "run": {k: run.get(k) for k in ("id", "title", "created", "settings")},
            "run_dir": str(s.runs.folder(ws, rid)),
            "gate": _gate(s, ws, run["settings"].get("gate_id")),
            "title": title,
            "comparisons": comparisons,
            "cap_total": s.settings.caps.cells_max_total,
            "versions": {"package": package_version(), "app": request.app.version},
            "param_names": ["title", "comparisons"],
        }

    ip = check_job_room(request)
    report, job = reports.create(ws, ip, rid, asked, spec)
    s.limits.note_job(ip)
    return {"job": s.jobs.view(job), "report": reports.view(ws, report)}


@router.get(REPORTS)
def list_reports(rid: str, request: Request, ws: WS):
    s, reports = st(request), service(request)
    with ws.lock:  # the records, which other requests' threads change
        s.runs.record(ws, rid)
        return {"run_id": rid, "reports": [reports.view(ws, r) for r in reports.of_run(ws, rid)]}


@router.get(REPORTS + "/{pid}")
def get_report(rid: str, pid: str, request: Request, ws: WS):
    s, reports = st(request), service(request)
    s.runs.record(ws, rid)
    return reports.view(ws, reports.record(ws, rid, pid))


@router.get(REPORTS + "/{pid}/report.pdf")
def get_pdf(rid: str, pid: str, request: Request, ws: WS):
    s, reports = st(request), service(request)
    s.runs.record(ws, rid)
    path = reports.pdf(ws, reports.record(ws, rid, pid))
    name = f"datanuggets-report-{rid}-{pid}.pdf"
    return FileResponse(path, media_type="application/pdf", headers=attachment(name))


@router.delete(REPORTS + "/{pid}", status_code=204)
def delete_report(rid: str, pid: str, request: Request, ws: WS):
    s, reports = st(request), service(request)
    with ws.lock:
        s.runs.record(ws, rid)
        rec = reports.record(ws, rid, pid)
        why = reports.in_use(ws, rec)
        if why:
            raise ApiError("wrong_state", why)
        reports.drop(ws, rec)
        ws.save()
    return Response(status_code=204)
