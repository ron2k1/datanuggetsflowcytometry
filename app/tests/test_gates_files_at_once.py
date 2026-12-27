"""A gate job's work in its worker (gate_work, run in-process here) with three of six files read
and gated at once: the step line and the job's log say how many files the gate runs at once before
any file's own step, the bar only goes up, and a cancel asked while the files are read takes while
the gate waits for one. The job's Reporter sees its .cancel file, the files already running
finish, no other file is started, no file's step is written, no gates.json and no thread is left.
The files are six copies of 202's recorded events (testkit's fcs_202). Also each gate job's part of
the memory share, and the spec POST /flow/gates queues: the server's jobs and workers."""

from __future__ import annotations

import math
import shutil
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from testkit import API, upload, wait_job

N_FILES, JOBS = 6, 3


@pytest.fixture(scope="module")
def paths(tmp_path_factory, fcs_202) -> list[str]:
    root = tmp_path_factory.mktemp("six")
    return [str(shutil.copyfile(fcs_202, root / f"f{i}.fcs")) for i in range(1, N_FILES + 1)]


@pytest.fixture
def at_once(monkeypatch):
    """JOBS files at once on any runner: 20 cores and no memory limit, as the package sees it."""
    from datanuggets_flow._pipeline import perfile

    monkeypatch.setattr(perfile, "cores", lambda: 20)
    monkeypatch.setattr(perfile, "memory_budget", lambda share: math.inf)


@pytest.fixture(scope="module", autouse=True)
def no_pyplot_left():
    """gate_work draws its figures in this process, which imports pyplot; it is taken out again
    after these tests, as the API's own process never imports it (test_flow checks that, whatever
    order the tests run in)."""
    had = "matplotlib.pyplot" in sys.modules
    yield
    if not had:
        sys.modules.pop("matplotlib.pyplot", None)


def _spec(paths: list[str], jobs: int | None = JOBS) -> dict:
    """A gate job's spec as POST /flow/gates queues it, with n_jobs jobs; a job queued before the
    gate ran files at once has no n_jobs (jobs None) and no jobs_at_once."""
    from dnapp.core.package import flow

    spec = {"paths": paths, "settings": flow.gate_settings({}, N_FILES).to_dict()}
    if jobs is not None:
        spec["n_jobs"] = jobs
    return spec


def _reporter(tmp_path: Path):
    """The job worker's own Reporter, which also keeps each p the worker asked for (the file it
    writes holds the running maximum, so only these show the order the steps came in) and sets
    seen once its check has raised the cancel."""
    from dnapp.features.jobs.worker import Cancelled, Reporter

    class Asked(Reporter):
        def __init__(self):
            super().__init__(str(tmp_path), "j1", [str(tmp_path)])
            self.asked: list[tuple[float, str | None, str | None]] = []
            self.seen = threading.Event()

        def progress(self, p, stage, message=None):
            self.asked.append((p, stage, message))
            super().progress(p, stage, message)

        def check(self):
            try:
                super().check()
            except Cancelled:
                self.seen.set()
                raise

    return Asked()


def _flow_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("datanuggets-flow")]


@pytest.mark.parametrize(
    ("jobs", "said", "logged"),
    [
        (JOBS, f"Gating: {JOBS} files at once", f"Gating: {JOBS} of {N_FILES} files at once"),
        (1, "Gating: one file at a time", "Gating: one file at a time"),
        # a job queued before the gate ran files at once, whose spec has no n_jobs
        (None, "Gating: one file at a time", "Gating: one file at a time"),
    ],
)
def test_the_step_line_says_how_many_files_run_at_once(
    paths, tmp_path, at_once, jobs, said, logged
):
    """The gate's first step, at the start of the bar, says how many files it reads and gates at
    once, which the job's log also gives, before file 1's lines; each file's step follows in file
    order, as one file at a time gives them."""
    from dnapp.core.config import PROGRESS_START
    from dnapp.features.gates.worker import gate_work

    rep = _reporter(tmp_path)
    assert gate_work(_spec(paths, jobs), rep, tmp_path / "g1") == {}
    assert rep.asked[0] == (PROGRESS_START, "gate", said)
    ps = [p for p, _, _ in rep.asked]
    assert ps == sorted(ps)
    files = [m for _, _, m in rep.asked[1:]]
    assert files == [f"Gated file {i} of {N_FILES}" for i in range(1, N_FILES + 1)]
    log = rep.log_path.read_text(encoding="utf-8").splitlines()
    first = next(i for i, line in enumerate(log) if line.startswith("File 1, f1.fcs: "))
    assert log.count(logged) == 1 and log.index(logged) < first
    assert (tmp_path / "g1" / "gates.json").is_file()
    assert not _flow_threads()


def test_a_cancel_takes_while_files_are_gated(paths, tmp_path, at_once, monkeypatch):
    """The three files at once are each being read, then the cancel is asked, as the API asks it
    (touching the job's .cancel file); each read is held until the worker has seen the cancel, then
    takes 0.3 s more, so the cancel can only take through the check the gate asks while it waits
    for file 1, not at file 1's event. No fourth file is read and no file's step comes."""
    from datanuggets_flow._pipeline import fcs

    from dnapp.features.gates.worker import gate_work
    from dnapp.features.jobs.worker import Cancelled

    rep, flowio = _reporter(tmp_path), fcs._flowio()
    met = threading.Barrier(JOBS, timeout=60)
    read, touched = [], []

    def flow_data(path, *args, only_text=False, **kwargs):
        if not only_text:  # a file's events read, not its TEXT segment alone
            read.append(Path(path).name)
            met.wait()  # every file running is being read
            rep.cancel_path.touch(exist_ok=True)
            touched.append(time.monotonic())
            rep.seen.wait(timeout=5)
            time.sleep(0.3)
        return flowio.FlowData(path, *args, only_text=only_text, **kwargs)

    monkeypatch.setattr(fcs, "_flowio", lambda: SimpleNamespace(FlowData=flow_data))
    with pytest.raises(Cancelled):
        gate_work(_spec(paths), rep, tmp_path / "g1")
    assert time.monotonic() - min(touched) < 2.0
    assert sorted(read) == [f"f{i}.fcs" for i in range(1, JOBS + 1)]
    # the gate said how many files it runs at once, then no file's step came
    assert [m for _, _, m in rep.asked] == [f"Gating: {JOBS} files at once"]
    assert not (tmp_path / "g1" / "gates.json").exists()
    assert not _flow_threads()


@pytest.mark.parametrize("jobs_at_once", [1, 2])
def test_each_gate_job_holds_its_part_of_the_memory_share(
    paths, tmp_path, monkeypatch, jobs_at_once
):
    """The server runs up to DN_WORKERS jobs at once, and the spec of each gate job says how many:
    its files at once fit in FLOW_MEMORY_SHARE over that many of the memory free, as a flow job's
    passes do, so the jobs together stay within FLOW_MEMORY_SHARE."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE
    from datanuggets_flow._pipeline import perfile

    from dnapp.features.gates.worker import gate_work

    monkeypatch.setattr(perfile, "cores", lambda: 20)
    asked = []

    def budget(share):
        asked.append(share)
        return math.inf

    monkeypatch.setattr(perfile, "memory_budget", budget)
    spec = _spec(paths) | {"jobs_at_once": jobs_at_once}
    assert gate_work(spec, _reporter(tmp_path), tmp_path / "g1") == {}
    assert asked == [FLOW_MEMORY_SHARE / jobs_at_once]


def test_the_gate_spec_carries_the_servers_jobs_and_workers(make_client, fcs_202):
    """POST /flow/gates gives the job the server's jobs (DN_JOBS, the files at once) and workers
    (DN_WORKERS, the jobs it runs at once, for the job to hold its part of the memory share), and
    the job runs in its worker with them, its log saying how many files it gated at once."""
    client = make_client(workers=2, jobs=3)
    for _ in range(2):
        assert upload(client, fcs_202).status_code == 201
    r = client.post(f"{API}/flow/gates", json={"uploads": ["u1", "u2"], "settings": {}})
    assert r.status_code == 202, r.text
    jid = r.json()["job"]["id"]
    job = next(j for j in client.app.state.dn.jobs.jobs.values() if j.record["id"] == jid)
    assert (job.spec["n_jobs"], job.spec["jobs_at_once"]) == (3, 2)
    done = wait_job(client, jid)
    assert done["status"] == "done", done
    assert any(line.startswith("Gating: ") for line in done["log_tail"]), done["log_tail"]
