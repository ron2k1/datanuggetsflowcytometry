"""GET /runs/{rid}/clusters/{cluster}/cells, GET /runs/{rid}/nuggets/{file}/{nugget0}/cells and
their .csv forms (contract section 3.9, docs/app/cell-rows.md). Plain defs: FastAPI runs them in
its threadpool, so a table being read never holds the event loop."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Query, Request
from fastapi import Path as P
from fastapi.responses import StreamingResponse

from dnapp.core.config import CELLROWS_PAGE, CELLROWS_PAGE_MAX
from dnapp.core.deps import WS, ip_of, own, st
from dnapp.core.errors import ApiError
from dnapp.core.http import attachment
from dnapp.core.state import State
from dnapp.core.workspace import Workspace
from dnapp.features.cellrows import csvout, page
from dnapp.features.cellrows.service import KIND, CellRows, Scope

router = APIRouter()
CLUSTER = "/runs/{rid}/clusters/{cluster}/cells"
NUGGET = "/runs/{rid}/nuggets/{file}/{nugget0}/cells"


def service(request: Request) -> CellRows:
    return own(request, KIND, CellRows)


def _scrubbed(s: State, f: Callable):
    """f(), with every refusal's message through the run's Scrubber."""
    try:
        return f()
    except ApiError as e:
        raise ApiError(e.code, s.scrub.text(e.message), e.param, headers=e.headers) from None


def _table(request: Request, ws: Workspace, rid: str, scope: Scope, ask: page.Ask) -> dict:
    s, svc = st(request), service(request)

    def answer() -> dict:
        run = svc.run(s, ws, rid)
        cluster = svc.check_scope(run, scope)
        # a table the server keeps has its rows: no events_N.csv is read again for its pages
        filled = svc.lookup(ws, run, scope, ask.file)
        rows = svc.scope_rows(run, scope) if filled is None else None
        record = svc.sources(s, ws, run)
        by = {int(f["number"]): f for f in record["files"]}
        counts = filled.counts if filled is not None else {n: len(r[0]) for n, r in rows.items()}
        matched, cap = page.check_ask(ask, run, scope, counts, by, s.settings.caps)
        if matched and filled is None:
            limit = s.settings.caps.cellrows_fills_per_ip_minute
            take = lambda: s.limits.take_per_minute(
                "cellrows_fills", ip_of(request), limit, "cells tables read"
            )
            filled = svc.fill(s, ws, run, scope, ask.file, rows, record, take)
        return page.body(run, scope, cluster, ask, filled, counts, by, record, s.settings.caps, cap)

    return _scrubbed(s, answer)


def _csv(request: Request, ws: Workspace, rid: str, scope: Scope, file: int | None):
    s, svc = st(request), service(request)
    caps = s.settings.caps

    def answer():
        run = svc.run(s, ws, rid)
        svc.check_scope(run, scope)
        # a table the server keeps is written as kept, its rows with it
        filled = svc.lookup(ws, run, scope, file)
        rows = svc.scope_rows(run, scope) if filled is None else None
        record = svc.sources(s, ws, run)
        by = {int(f["number"]): f for f in record["files"]}
        counts = filled.counts if filled is not None else {n: len(r[0]) for n, r in rows.items()}
        counts = {n: c for n, c in counts.items() if c}
        matched = page.check_file(file, scope, counts, by)
        exp = caps.cellrows_export_max
        if exp is not None and matched > exp:
            # one file already: picking a file can't help, so name the run's table that lists them
            one = file if file is not None else (scope.file if scope.nugget else None)
            head = f"The CSV would hold {matched:,} cells, more than the {exp:,} this server exports at once"
            raise ApiError(
                "too_large",
                f"{head}. Pick one file."
                if one is None
                else f"{head}, all of them in {by[one]['name']}: the run's events_{one}.csv lists them, and the app run on your own computer (local mode) exports them all.",
                "file",
            )
        s.limits.take_per_minute(
            "cellrows_exports",
            ip_of(request),
            caps.cellrows_exports_per_ip_minute,
            "cells CSV exports",
        )
        numbers = [n for n in sorted(counts) if file is None or n == file]
        # every file is checked before the first byte goes out, so a refusal is a JSON error; a
        # file to be read is admitted on its cells, and a kept table reads none
        paths = {
            n: svc.preflight(s, ws, run, by[n], record, counts[n] if filled is None else None)[0]
            for n in numbers
        }
        body = csvout.stream(svc, run, scope, file, rows, counts, by, paths, filled)
        return StreamingResponse(body, media_type="text/csv; charset=utf-8",
                                 headers=attachment(csvout.csv_name(rid, scope, file)))  # fmt: skip

    return _scrubbed(s, answer)


Limit = Query(CELLROWS_PAGE, ge=1, le=CELLROWS_PAGE_MAX)


@router.get(CLUSTER)
def get_cluster_cells(
    rid: str, request: Request, ws: WS, cluster: int = P(ge=1), file: int | None = Query(None, ge=1),
    sort: str = "file", order: str = "asc", offset: int = Query(0, ge=0), limit: int = Limit,
    at: int | None = Query(None, ge=0), at_file: int | None = Query(None, ge=1),
):  # fmt: skip
    ask = page.Ask(file, sort, order, offset, limit, at, at_file)
    return _table(request, ws, rid, Scope(cluster=cluster), ask)


@router.get(NUGGET)
def get_nugget_cells(
    rid: str, request: Request, ws: WS, file: int = P(ge=1), nugget0: int = P(ge=0),
    sort: str = "file", order: str = "asc", offset: int = Query(0, ge=0), limit: int = Limit,
    at: int | None = Query(None, ge=0),
):  # fmt: skip
    ask = page.Ask(None, sort, order, offset, limit, at, None)
    return _table(request, ws, rid, Scope(file=file, nugget0=nugget0), ask)


@router.get(CLUSTER + ".csv")
def get_cluster_csv(
    rid: str, request: Request, ws: WS, cluster: int = P(ge=1), file: int | None = Query(None, ge=1)
):
    return _csv(request, ws, rid, Scope(cluster=cluster), file)


@router.get(NUGGET + ".csv")
def get_nugget_csv(rid: str, request: Request, ws: WS, file: int = P(ge=1), nugget0: int = P(ge=0)):
    return _csv(request, ws, rid, Scope(file=file, nugget0=nugget0), None)
