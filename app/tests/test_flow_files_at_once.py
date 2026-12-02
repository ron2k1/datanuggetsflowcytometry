"""A flow job's work in its worker (flow_work, run in-process here) with three of six files read
and worked on at once: the bar only goes up, its per-file steps in file order, the step line and
the job's log say how many files the nuggets pass runs at once before any file's nuggets are made,
and a cancel asked while the files' nuggets are made takes while the pass waits for a file. The
job's Reporter sees its .cancel file, the files already running finish, no other file is started,
no file's nuggets step is written and no thread is left. The files are six copies of 202's recorded events (testkit's
fcs_202), gated by the package's gate stage. Each job's part of the memory share, and a cells
table read's beside them (flow.read_memory)."""

from __future__ import annotations

import math
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

N_FILES, JOBS = 6, 3
SMALL = {"dn_num1": 1500, "dn_num2": 150, "k": 12, "tsne": False}


@pytest.fixture(scope="module")
def gates(tmp_path_factory, fcs_202) -> Path:
    from dnapp.core.package import flow

    root = tmp_path_factory.mktemp("six")
    paths = [shutil.copyfile(fcs_202, root / f"f{i}.fcs") for i in range(1, N_FILES + 1)]
    out = root / "g1"
    out.mkdir()
    flow.gate_stage(paths, out, flow.gate_settings({}, N_FILES), on_event=lambda ev: None)
    return out


@pytest.fixture
def at_once(monkeypatch):
    """JOBS files at once on any runner: 20 cores and no memory limit, as the package sees it."""
    from datanuggets_flow._pipeline import perfile

    monkeypatch.setattr(perfile, "cores", lambda: 20)
    monkeypatch.setattr(perfile, "memory_budget", lambda share: math.inf)


@pytest.fixture(scope="module", autouse=True)
def no_pyplot_left():
    """The gate stage and flow_work draw their figures in this process, which imports pyplot; it
    is taken out again after these tests, as the API's own process never imports it (test_flow
    checks that, whatever order the tests run in)."""
    had = "matplotlib.pyplot" in sys.modules
    yield
    if not had:
        sys.modules.pop("matplotlib.pyplot", None)


def _spec(gates: Path, jobs: int = JOBS) -> dict:
    from dnapp.core.package import flow

    sent = dict(flow.cluster_defaults(), **SMALL, n_jobs=jobs)
    return {
        "gates": str(gates),
        "gate_figures": [],
        "pops": [[1]] * N_FILES,
        "settings": flow.cluster_settings(sent).to_dict(),
    }


def _reporter(tmp_path: Path):
    """The job worker's own Reporter, which also keeps each p the worker asked for: the file it
    writes holds the running maximum, so only these show the order the steps came in."""
    from dnapp.features.jobs.worker import Reporter

    class Asked(Reporter):
        def __init__(self):
            super().__init__(str(tmp_path), "j1", [str(tmp_path)])
            self.asked: list[tuple[float, str | None, str | None]] = []

        def progress(self, p, stage, message=None):
            self.asked.append((p, stage, message))
            super().progress(p, stage, message)

    return Asked()


def _flow_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("datanuggets-flow")]


@pytest.mark.parametrize(
    ("jobs", "said", "logged"),
    [
        (
            JOBS,
            f"Nuggets: {JOBS} files at once",
            f"Nuggets: {JOBS} of {N_FILES} files at once, 1 job each",
        ),
        (1, "Nuggets: one file at a time", "Nuggets: one file at a time"),
    ],
)
def test_the_bar_only_goes_up_with_each_files_steps_in_file_order(
    gates, tmp_path, at_once, jobs, said, logged
):
    """The nuggets pass's first step, at its start on the bar, says how many files it runs at
    once, which the job's log also gives, with each one's jobs, before file 1's line."""
    from dnapp.core.config import FLOW_STEPS
    from dnapp.features.flow.worker import flow_work

    rep = _reporter(tmp_path)
    assert flow_work(_spec(gates, jobs), rep, tmp_path / "run") == {"k": SMALL["k"]}
    ps = [p for p, _, _ in rep.asked]
    assert ps == sorted(ps)
    for stage, step in (("channels", "Channels: read"), ("nuggets", "Nuggets for")):
        files = [m for _, s, m in rep.asked if s == stage and m.startswith(step)]
        assert files == [f"{step} file {i} of {N_FILES}" for i in range(1, N_FILES + 1)]
    steps = [(p, m) for p, s, m in rep.asked if s == "nuggets"]
    assert steps[0] == (FLOW_STEPS["nuggets_from"], said)
    assert len(steps) == 1 + N_FILES
    log = rep.log_path.read_text(encoding="utf-8").splitlines()
    first = next(i for i, line in enumerate(log) if line.startswith("File 1, f1.fcs: "))
    assert log.count(logged) == 1 and log.index(logged) < first
    assert not _flow_threads()


def test_a_cancel_takes_while_the_files_nuggets_are_made(gates, tmp_path, at_once, monkeypatch):
    """The three files at once each start create_dn, then the cancel is asked, as the API asks it
    (touching the job's .cancel file); each create_dn takes a second more, longer than the pass's
    wait between checks, so the worker sees the cancel before file 1's nuggets step."""
    from datanuggets_flow._pipeline import clustering

    from dnapp.features.flow.worker import flow_work
    from dnapp.features.jobs.worker import Cancelled

    rep, real, made = _reporter(tmp_path), clustering.create_dn, []
    met = threading.Barrier(JOBS, timeout=60)

    def create_dn(x, **kwargs):
        made.append(len(x))
        met.wait()  # every file running is making its nuggets
        rep.cancel_path.touch(exist_ok=True)
        time.sleep(1.0)
        return real(x, **kwargs)

    monkeypatch.setattr(clustering, "create_dn", create_dn)
    with pytest.raises(Cancelled):
        flow_work(_spec(gates), rep, tmp_path / "run")
    assert len(made) == JOBS
    # the pass said how many files it runs at once, then no file's nuggets step came
    assert [m for _, s, m in rep.asked if s == "nuggets"] == [f"Nuggets: {JOBS} files at once"]
    assert not _flow_threads()


@pytest.mark.parametrize("jobs_at_once", [1, 2])
def test_each_flow_job_holds_its_part_of_the_memory_share(
    gates, tmp_path, monkeypatch, jobs_at_once
):
    """The server runs up to DN_WORKERS jobs at once (two by default in local mode), and the spec
    of each flow job says how many: each pass of the job admits its files at once within
    FLOW_MEMORY_SHARE over that many of the memory free, so two jobs at once together stay within
    FLOW_MEMORY_SHARE, and a server running one job at a time gives it the whole share, as the
    command has."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE
    from datanuggets_flow._pipeline import perfile

    from dnapp.features.flow.worker import flow_work

    monkeypatch.setattr(perfile, "cores", lambda: 20)
    asked = []

    def budget(share):
        asked.append(share)
        return math.inf

    monkeypatch.setattr(perfile, "memory_budget", budget)
    spec = _spec(gates) | {"jobs_at_once": jobs_at_once}
    assert flow_work(spec, _reporter(tmp_path), tmp_path / "run") == {"k": SMALL["k"]}
    assert asked and set(asked) == {FLOW_MEMORY_SHARE / jobs_at_once}


def test_a_cells_tables_read_plans_within_its_part_of_the_memory_share(monkeypatch):
    """flow.read_memory, which admits a cells table's read: the package's estimate of a run's
    read, and the memory share split between the readers asked for (the table's read and the flow
    jobs the server runs at once, test_cell_rows.py), the whole share for one."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE, FLOW_READ_PEAK
    from datanuggets_flow._pipeline import perfile

    from dnapp.core.package import flow

    monkeypatch.setattr(perfile, "memory_budget", lambda share: int(share * 1_000_000))
    need, budget = flow.read_memory(100, 4, 10, 3)
    assert need == int(FLOW_READ_PEAK * 100 * 4 * 8 + 3 * 10 * 4 * 8)
    assert budget == int(FLOW_MEMORY_SHARE / 3 * 1_000_000)
    assert flow.read_memory(100, 4, 10)[1] == int(FLOW_MEMORY_SHARE * 1_000_000)
    monkeypatch.setattr(perfile, "memory_budget", lambda share: None)
    assert flow.read_memory(100, 4, 10, 3)[1] is None
