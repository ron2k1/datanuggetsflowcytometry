"""The reports of a workspace's runs: their records in meta.json (kind "reports"), their folders
(<workspace>/reports/<pid>, with report.pdf and report.json once the job is done), their JSON,
the cap on a run's reports, and Reports, the runs' RunUser: a run with a report still being made
cannot be deleted, and a run's delete takes its reports with it."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from dnapp.core.config import API_PREFIX, REPORT_PDF, REPORTS_DIR, Settings
from dnapp.core.errors import ApiError, not_found
from dnapp.core.protocols import ACTIVE, Job, JobRunner
from dnapp.core.workspace import Workspace, iso

KIND = "reports"  # the meta.json record kind, and the workspace body's key
JOB = "report"  # the job kind


class Reports:
    def __init__(self, settings: Settings, jobs: JobRunner, clock: Callable[[], float]):
        self.settings, self.jobs, self.clock = settings, jobs, clock

    # ---- records ----

    def of_run(self, ws: Workspace, rid: str) -> list[dict]:
        """The run's reports, oldest first."""
        held = [r for r in ws.records(KIND).values() if r["run_id"] == rid]
        return sorted(held, key=lambda r: int(r["id"][1:]))

    def record(self, ws: Workspace, rid: str, pid: str) -> dict:
        """The report, or 404 for an unknown id or a report of another run."""
        rec = ws.records(KIND).get(pid)
        if rec is None or rec["run_id"] != rid:
            raise not_found("report")
        return rec

    def status(self, ws: Workspace, rec: dict) -> str:
        return self.jobs.status(ws, rec["job"])

    def job(self, ws: Workspace, rec: dict) -> Job:
        return self.jobs.get(ws, rec["job"])

    def folder(self, ws: Workspace, pid: str) -> Path:
        return ws.dir(REPORTS_DIR) / pid

    def pdf(self, ws: Workspace, rec: dict) -> Path:
        """The done report's PDF; 409 while its job runs or after it failed, 404 if it is gone."""
        if self.status(ws, rec) != "done":
            raise ApiError("wrong_state", f"Report {rec['id']} is not done.")
        path = self.folder(ws, rec["id"]) / REPORT_PDF
        if not path.is_file():
            raise not_found("report")
        return path

    def create(self, ws: Workspace, ip: str, rid: str, asked: dict, spec: Callable[[], dict]):
        """A new report of the run, its job queued: spec() builds the job's spec under ws.lock,
        so the gate it snapshots cannot go between the check and the job. 409 once the run
        holds reports_per_run reports, none evicted. The caller checked the job room."""
        cap = self.settings.caps.reports_per_run
        with ws.lock:
            if cap is not None and len(self.of_run(ws, rid)) >= cap:
                raise ApiError(
                    "wrong_state",
                    f"Run {rid} holds {cap} reports, the most this server keeps for a run; "
                    "delete one first.",
                )
            body = spec()
            pid = ws.next_id(KIND)
            created = iso(self.clock())
            full = body | {"pid": pid, "created": created, "out": str(self.folder(ws, pid))}
            job = self.jobs.submit(ws, JOB, full, ip)
            rec = {
                "id": pid,
                "run_id": rid,
                "created": created,
                "job": job.record["id"],
                "title": asked["title"],
                "request": {"comparisons": asked["comparisons"]},
            }
            ws.records(KIND)[pid] = rec
            ws.save()
        return rec, job

    def in_use(self, ws: Workspace, rec: dict) -> str | None:
        """Why the report cannot be deleted now (its job is queued or running), or None."""
        if self.status(ws, rec) in ACTIVE:
            return f"Report {rec['id']} is still being made; cancel job {rec['job']} first."
        return None

    def drop(self, ws: Workspace, rec: dict) -> None:
        """Removes a report's folder and record, its job ended; the caller holds ws.lock and
        saves."""
        shutil.rmtree(self.folder(ws, rec["id"]), ignore_errors=True)
        del ws.records(KIND)[rec["id"]]

    def recover(self, ws: Workspace) -> None:
        """At boot, once the jobs are loaded: removes every report folder that is not a done
        report's (a job the server's stop cut off, failed by now, or a folder with no record)."""
        with ws.lock:
            root = ws.dir(REPORTS_DIR)
            if not root.is_dir():
                return
            done = {
                r["id"] for r in ws.records(KIND).values() if self.status(ws, r) == "done"
            }  # fmt: skip
            for folder in root.iterdir():
                if folder.name not in done:
                    shutil.rmtree(folder, ignore_errors=True)

    # ---- JSON ----

    def view(self, ws: Workspace, rec: dict) -> dict:
        """A report's JSON: its record, its job's status, and once done its pages, size and
        download link; error is the job's when it failed or was cancelled."""
        info = self.jobs.info(ws, rec["job"])
        status = self.status(ws, rec)
        done = (info.get("_info") or {}) if status == "done" else {}
        progress = info.get("progress", 0.0)
        if status == "running":  # the record holds the bar as last viewed; the worker's is newer
            progress = self.jobs.view(self.job(ws, rec))["progress"]
        return {
            "id": rec["id"],
            "run_id": rec["run_id"],
            "status": status,
            "created": rec["created"],
            "job": rec["job"],
            "title": rec["title"],
            "request": rec["request"],
            "progress": progress,
            "pages": done.get("pages"),
            "bytes": done.get("bytes"),
            "error": info.get("error") if status in ("failed", "cancelled") else None,
            "url": (
                f"{API_PREFIX}/runs/{rec['run_id']}/reports/{rec['id']}/report.pdf"
                if status == "done"
                else None
            ),
        }

    def listing(self, ws: Workspace) -> list[dict]:
        """Every report of ws, for GET /workspace (its caller holds ws.lock)."""
        held = sorted(ws.records(KIND).values(), key=lambda r: int(r["id"][1:]))
        return [self.view(ws, r) for r in held]

    # ---- RunUser ----

    def run_in_use(self, ws: Workspace, rid: str) -> str | None:
        for rec in self.of_run(ws, rid):
            why = self.in_use(ws, rec)
            if why:
                return why
        return None

    def run_deleted(self, ws: Workspace, rid: str) -> None:
        for rec in self.of_run(ws, rid):
            self.drop(ws, rec)
        ws.save()
