"""The gate stage with several files read and gated at once, on the recorded cases 154, 202 and
223 read as five files: every output, event and warning is the same at any n_jobs and whatever
order the files finish in, but for the plan event's data, which says how many files run at once;
the first file settles the channels the others are gated on; the lowest-numbered file that fails
stops the run with its own error, file 1 too while later files wait for its channels; a cancel
check stops it between files; and the files at once fit the run's share of the memory free. No
thread is left behind."""

import json
import math
import re
import threading
import time
import warnings
from pathlib import Path

import flowio
import numpy as np
import pytest
from datanuggets import DataNuggetWarning

from datanuggets_flow._defaults import (
    FLOW_GATE_WORK_BYTES,
    FLOW_MEMORY_SHARE,
    FLOW_READ_PEAK,
    FLOW_THREAD_PREFIX,
)
from datanuggets_flow._pipeline import perfile
from datanuggets_flow.exceptions import FlowError
from datanuggets_flow.pipeline import StageEvent, gate_files, gate_stage
from datanuggets_flow.settings import GateSettings
from flowcases import load_case, read_202

NAMES = ("154.fcs", "202.fcs", "223.fcs", "154b.fcs", "202b.fcs")
CHANNELS = ["FSC-A", "SSC-A"]


class _Stop(Exception):
    pass


def _flow_threads():
    return [t for t in threading.enumerate() if t.name.startswith(FLOW_THREAD_PREFIX)]


def _case(path):
    """The recorded case a file is named for: the digits its name starts with."""
    return load_case(re.match(r"\d+", Path(path).stem).group())


def _events(path):
    c = _case(path)
    return np.column_stack((c.fsc, c.ssc)), list(CHANNELS), ["", ""]


def _read(path):
    """The file's recorded events, with a warning that it was read, as a spillover matrix gives
    one."""
    warnings.warn(f"{Path(path).name} was read", DataNuggetWarning, stacklevel=2)
    return _events(path)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Each file written as an FCS file of its case's events, so the gate folder can record its
    size and hash; the stand-in readers give the same events."""
    folder = tmp_path_factory.mktemp("fcs")
    for name in NAMES:
        events, pnn, _ = _events(name)
        with (folder / name).open("wb") as handle:
            flowio.create_fcs(handle, events.ravel(), pnn)
    return [folder / name for name in NAMES]


@pytest.fixture(autouse=True)
def twenty_cores_and_no_memory_limit(monkeypatch):
    """The files at once set by n_jobs and 20 cores alone, whatever this machine has; the last
    test sets the memory limit."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    monkeypatch.setattr(perfile, "memory_budget", lambda share=FLOW_MEMORY_SHARE: math.inf)


def _stage(paths, out, n_jobs, read=_read, **kw):
    """gate_stage into the new folder out: the folder, its events and its warnings."""
    out.mkdir()
    events = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        gate_stage(
            paths, out, GateSettings(), read=read, on_event=events.append, n_jobs=n_jobs, **kw
        )
    return out, events, [(w.category, str(w.message)) for w in caught]


def _event(e):
    """An event as compared across n_jobs: the plan event's data says how the run shared n_jobs
    out, so it is left out."""
    data = None if e.file is None else e.data
    return e.stage, e.file, e.n_files, e.message, data


def _outputs(out):
    """Every file of the gate folder: gates.json but for the time it was made, and the bytes of
    the rest, gates.npz (np.savez dates its zip entries 1980-01-01) and the figures."""
    found = {}
    for path in sorted(out.iterdir()):
        if path.name == "gates.json":
            record = json.loads(path.read_text(encoding="utf-8"))
            del record["created"]
            found[path.name] = record
        else:
            found[path.name] = path.read_bytes()
    return found


def assert_same_gates(got, want):
    (out, events, caught), (out0, events0, caught0) = got, want
    assert _outputs(out) == _outputs(out0)
    assert [_event(e) for e in events] == [_event(e) for e in events0]
    assert caught == caught0


@pytest.fixture(scope="module")
def one_at_a_time(files, tmp_path_factory):
    """The stage at n_jobs 1, every file in turn on the calling thread."""
    return _stage(files, tmp_path_factory.mktemp("serial") / "out", 1)


@pytest.mark.parametrize(("n_jobs", "at_once"), [(2, 2), (-1, 5)])
def test_every_gate_output_is_the_same_whatever_n_jobs(
    files, one_at_a_time, tmp_path, close_figures, n_jobs, at_once
):
    want = one_at_a_time
    assert sorted(p.name for p in want[0].iterdir()) == [
        "gates.json",
        "gates.npz",
        "gates.png",
        "local_maxima.png",
    ]
    read = [m for c, m in want[2] if c is DataNuggetWarning]
    assert read == [f"{name} was read" for name in NAMES]  # in file order
    got = _stage(files, tmp_path / "out", n_jobs)
    assert got[1][0].data == {"files": len(NAMES), "at_once": at_once}
    assert want[1][0].data == {"files": len(NAMES), "at_once": 1}
    assert_same_gates(got, want)
    assert not _flow_threads()


def test_files_finishing_in_any_order_change_nothing(files, one_at_a_time, tmp_path, close_figures):
    """Each file's read waits for the file after it to be read, so the last is read first on a
    runner of any speed; the samples, events and warnings still come in file order."""
    finished, read_yet = [], [threading.Event() for _ in NAMES]

    def read(path):
        i = NAMES.index(Path(path).name)
        if i + 1 < len(NAMES):
            assert read_yet[i + 1].wait(60)
        finished.append(i)
        read_yet[i].set()
        return _read(path)

    assert_same_gates(_stage(files, tmp_path / "out", -1, read), one_at_a_time)
    assert finished == list(reversed(range(len(NAMES))))
    assert not _flow_threads()


@pytest.mark.parametrize(("n_jobs", "at_once"), [(3, 3), (1, 1)])
def test_the_plan_event_comes_first_and_says_how_many_files_run_at_once(n_jobs, at_once):
    """The first event is "gate" with file None and an empty message, so the command prints
    nothing for it, sent on the calling thread before any file is read; its data is the files and
    how many run at once, for a backend to show while they run."""
    seen, caller = [], threading.get_ident()

    def read(path):
        seen.append(("read", Path(path).name))
        return _events(path)

    def on_event(e):
        seen.append((e, threading.get_ident()))

    paths = [Path(n) for n in NAMES]
    gate_files(paths, GateSettings(), read=read, on_event=on_event, n_jobs=n_jobs)
    plan = StageEvent("gate", None, len(NAMES), "", {"files": len(NAMES), "at_once": at_once})
    assert seen[0] == (plan, caller)
    gated = [(e.stage, e.file, t) for e, t in seen if isinstance(e, StageEvent)]
    assert gated == [("gate", None, caller)] + [("gate", i, caller) for i in range(1, 6)]
    assert sorted(n for kind, n in seen if kind == "read") == sorted(NAMES)


def _failing_first(kind):
    """A reader whose file 1 fails as kind says while the later files are being read, each of
    them 0.2 s; the error the run should raise, and the files whose events come before it."""

    def read(path):
        name = Path(path).name
        warnings.warn(f"{name} was read", DataNuggetWarning, stacklevel=2)
        events, pnn, pns = _events(path)
        if name != NAMES[0]:
            time.sleep(0.2)
            return events, pnn, pns
        time.sleep(0.05)  # the later files have started
        if kind == "unreadable":
            raise OSError("bad 154")
        return events, (["Time", "X"] if kind == "nothing to gate" else ["X", "Y"]), pns

    if kind == "unreadable":
        return read, OSError, None, "bad 154", 0
    if kind == "nothing to gate":
        message = "154.fcs has no channel left to gate on; its channels: Time, X; set ssc to one"
        return read, FlowError, "ssc", message, 0
    # file 1 settles the channels on X and Y, which file 2 doesn't have
    message = "202.fcs has no channel X; its channels: FSC-A, SSC-A; set fsc to one"
    return read, FlowError, "fsc", message, 1


@pytest.mark.parametrize("kind", ["unreadable", "nothing to gate", "other channels"])
@pytest.mark.parametrize("n_jobs", [1, 3])
def test_file_ones_failure_stops_the_run_whatever_n_jobs(n_jobs, kind):
    """File 1 settles the channels the others are gated on, so while it is read they wait for it.
    Its failure stops the run with its own error, as one file at a time, and the files waiting
    don't hang; channels from file 1 that a later file lacks stop the run at that file."""
    read, error, param, message, before = _failing_first(kind)
    events = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(error) as e:
            gate_files(
                [Path(n) for n in NAMES],
                GateSettings(),
                read=read,
                on_event=events.append,
                n_jobs=n_jobs,
            )
    assert str(e.value) == message
    assert getattr(e.value, "param", None) == param
    assert [(ev.stage, ev.file) for ev in events] == [("gate", None)] + [
        ("gate", i) for i in range(1, before + 1)
    ]
    read_lines = [str(w.message) for w in caught if w.category is DataNuggetWarning]
    assert read_lines == [f"{n} was read" for n in NAMES[: before + 1]]
    assert not _flow_threads()


@pytest.mark.parametrize("n_jobs", [1, 3])
def test_a_later_file_without_file_ones_channel_fails_in_order(n_jobs):
    """File 3 has no FSC-A, the channel file 1 settles on: its FlowError, with the message and
    param one file at a time gives, comes after files 1 and 2's events, though file 3 is read
    first."""

    def read(path):
        name = Path(path).name
        warnings.warn(f"{name} was read", DataNuggetWarning, stacklevel=2)
        events, pnn, pns = _events(path)
        if name == NAMES[2]:
            return events, ["FSC-H", "SSC-H"], pns
        time.sleep(0.1)
        return events, pnn, pns

    events = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(FlowError) as e:
            gate_files(
                [Path(n) for n in NAMES],
                GateSettings(),
                read=read,
                on_event=events.append,
                n_jobs=n_jobs,
            )
    message = "223.fcs has no channel FSC-A; its channels: FSC-H, SSC-H; set fsc to one"
    assert (e.value.param, str(e.value)) == ("fsc", message)
    assert [(ev.stage, ev.file) for ev in events] == [("gate", None), ("gate", 1), ("gate", 2)]
    read_lines = [str(w.message) for w in caught if w.category is DataNuggetWarning]
    assert read_lines == [f"{n} was read" for n in NAMES[:3]]
    assert not _flow_threads()


@pytest.mark.parametrize("n_jobs", [1, 2])
def test_check_is_asked_before_each_file_and_a_raise_stops_the_run(n_jobs):
    """check, a backend's cancel check, is asked before each file starts: five times or more for
    five files, more while files run at once and the calling thread waits. One that raises on its
    third call stops the run with its error, and no thread is left."""
    paths = [Path(n) for n in NAMES]
    calls = []
    gate_files(paths, GateSettings(), read=_events, n_jobs=n_jobs, check=lambda: calls.append(1))
    assert len(calls) == len(NAMES) if n_jobs == 1 else len(calls) >= len(NAMES)

    calls, events = [], []

    def check():
        calls.append(1)
        if len(calls) == 3:
            raise _Stop

    with pytest.raises(_Stop):
        gate_files(
            paths, GateSettings(), read=_events, on_event=events.append, n_jobs=n_jobs, check=check
        )
    assert len(calls) == 3
    if n_jobs == 1:  # the check before file 3
        assert [(e.stage, e.file) for e in events] == [("gate", None), ("gate", 1), ("gate", 2)]
    assert not _flow_threads()


def test_the_files_at_once_fit_the_memory_share(tmp_path, monkeypatch):
    """Three FCS files of 202's events, read by read_fcs: the run reads each one's $TOT and $PAR
    from its TEXT segment and holds as many at once as fit in the memory free it is given, with
    memory_share reaching the memory probe."""
    events, pnn, _ = read_202(None)
    paths = []
    for name in ("a.fcs", "b.fcs", "c.fcs"):
        with (tmp_path / name).open("wb") as handle:
            flowio.create_fcs(handle, events.ravel(), pnn)
        paths.append(tmp_path / name)
    n, p = events.shape
    peak = FLOW_READ_PEAK * 8 * n * p + FLOW_GATE_WORK_BYTES * n
    asked = []

    def budget(share):
        asked.append(share)
        return 2.5 * peak

    monkeypatch.setattr(perfile, "memory_budget", budget)
    seen = []
    gate_files(paths, GateSettings(), on_event=seen.append, n_jobs=-1, memory_share=0.3)
    assert seen[0].data == {"files": 3, "at_once": 2}
    assert asked == [0.3]
    seen.clear()
    gate_files(paths, GateSettings(), on_event=seen.append, n_jobs=-1)
    assert asked == [0.3, FLOW_MEMORY_SHARE]
    assert not _flow_threads()


@pytest.mark.parametrize(
    ("kw", "error", "match"),
    [
        ({"memory_share": 0}, ValueError, "memory_share"),
        ({"memory_share": -0.5}, ValueError, "memory_share"),
        ({"memory_share": 1.5}, ValueError, "memory_share"),
        ({"memory_share": math.nan}, ValueError, "memory_share"),
        ({"n_jobs": 0}, FlowError, "n_jobs is 0; it takes -1"),
        ({"n_jobs": -2}, FlowError, "n_jobs is -2; it takes -1"),
    ],
)
def test_a_bad_share_or_n_jobs_is_refused_before_any_read(tmp_path, kw, error, match):
    def read(path):
        pytest.fail("read before the checks")

    paths = [Path(n) for n in NAMES]
    for stage in (
        lambda: gate_files(paths, GateSettings(), read=read, **kw),
        lambda: gate_stage(paths, tmp_path, GateSettings(), read=read, **kw),
    ):
        with pytest.raises(error, match=match):
            stage()
    assert list(tmp_path.iterdir()) == []
