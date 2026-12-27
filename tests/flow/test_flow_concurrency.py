"""The clustering passes with several files read and worked on at once, on 202's recorded events
read as five files, each at another fluorescence gain and keeping other populations: every table,
figure and run.json field but n_jobs, every event and every warning is the same at any n_jobs and
whatever order the files finish in, but for the nuggets pass's first event, which says how many
files it runs at once; each file's create_dn gets its share of n_jobs; no more than
the files at once are read and held; the events come on the calling thread in file order; the
lowest-numbered file that fails stops the run with its own error; and a handler that raises leaves
no thread behind. tests/flow/test_flow_perfile.py tests the scheduler itself."""

import json
import math
import threading
import time
import warnings
import weakref
from pathlib import Path

import datanuggets
import pytest
from datanuggets import DataNuggetWarning

from datanuggets_flow import pick, pipeline, state
from datanuggets_flow._defaults import FLOW_MEMORY_SHARE, FLOW_THREAD_PREFIX
from datanuggets_flow._pipeline import clustering, perfile
from datanuggets_flow.exceptions import FlowError
from datanuggets_flow.pipeline import StageEvent, cluster_stage, gate_files
from datanuggets_flow.settings import ClusterSettings, GateSettings
from flowcases import read_202

NAMES = ("a.fcs", "b.fcs", "c.fcs", "d.fcs", "e.fcs")
GAINS = (1.0, 40.0, 3.0, 0.5, 10.0)  # each file's fluorescence, read at another gain
CHOSEN = [[1], [6], [3], [6], [1, 6]]
POPS = "1;6;3;6;1,6"
CHANNELS = ["FJComp-Alexa Fluor 700-A", "FJComp-BV510-A", "FJComp-Spark Blue-A"]
# b.fcs and d.fcs keep fewer cells than dn_num1, so create_dn warns that it returns them as they are
SMALL = {"dn_num1": 3000, "dn_num2": 40, "k": 4, "cells_per_file": 100, "tsne": False}
SCHEDULE = ("at_once", "n_jobs")  # the nuggets pass's first event's data that n_jobs sets
VARIANTS = {
    "auto": {},  # every pass: the default channels checked, the auto cofactor, the Scale stage
    "filters": {"row_filters": ("FJComp-BV510-A > 10000",), "method": "tree", "cofactor": 6000.0},
}


class _Stop(Exception):
    pass


def _flow_threads():
    return [t for t in threading.enumerate() if t.name.startswith(FLOW_THREAD_PREFIX)]


def _events(name):
    events, pnn, pns = read_202(None)
    events[:, 2:] *= GAINS[NAMES.index(name)]
    return events, pnn, pns


def _read(path):
    """The file's events, with a warning that it was read, as a spillover matrix gives one."""
    name = Path(path).name
    warnings.warn(f"{name} was read", DataNuggetWarning, stacklevel=2)
    return _events(name)


@pytest.fixture(scope="module")
def gated():
    return gate_files([Path(n) for n in NAMES], GateSettings(), read=read_202)


@pytest.fixture(autouse=True)
def no_memory_limit(monkeypatch):
    """The files at once set by n_jobs and the cores alone, whatever memory this machine has
    free; test_flow_perfile tests the limit."""
    monkeypatch.setattr(perfile, "memory_budget", lambda share: math.inf)


def _run(gated, out, settings, read=_read, **kw):
    """The run in out, with run.json, its events, its warnings, and its kept files."""
    out.mkdir()
    events = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = cluster_stage(
            gated, CHOSEN, out, settings, read=read, on_event=events.append, **kw
        )
    state.write_run(
        out,
        Path("gates"),
        settings,
        CHOSEN,
        result.channels,
        result.labels,
        scaling=result.pool.scaling,
        cofactor=result.cofactor,
        pool=result.pool,
    )
    return out, events, [(w.category, str(w.message)) for w in caught], result.kept


def _event(e):
    data = {k: v.to_csv() if hasattr(v, "to_csv") else repr(v) for k, v in e.data.items()}
    if (e.stage, e.file) == ("nuggets", None):
        data = {k: v for k, v in data.items() if k not in SCHEDULE}
    return e.stage, e.file, e.n_files, e.message, data


def _record(out):
    record = json.loads((out / "run.json").read_text(encoding="utf-8"))
    del record["created"], record["settings"]["n_jobs"]
    return record


def _kept(kept):
    arrays = ("centers", "weights", "scales", "assignments")
    return [
        (kp.number, kp.name, kp.rows.tobytes(), *(getattr(kp.dn, a).tobytes() for a in arrays))
        + (None if kp.means is None else kp.means.tobytes(),)
        for kp in kept
    ]


def assert_same_run(got, want):
    (out, events, caught, kept), (out0, events0, caught0, kept0) = got, want
    names = sorted(p.name for p in out0.iterdir())
    assert sorted(p.name for p in out.iterdir()) == names
    differ = [
        n for n in names if n != "run.json" and (out / n).read_bytes() != (out0 / n).read_bytes()
    ]
    assert differ == []
    assert _record(out) == _record(out0)
    assert [_event(e) for e in events] == [_event(e) for e in events0]
    assert caught == caught0
    assert _kept(kept) == _kept(kept0)


@pytest.fixture(scope="module")
def one_at_a_time(gated, tmp_path_factory):
    """Each variant run with n_jobs 1, every file in turn on the calling thread."""
    return {
        name: _run(
            gated, tmp_path_factory.mktemp(name) / "out", ClusterSettings(**SMALL, **kw, n_jobs=1)
        )
        for name, kw in VARIANTS.items()
    }


@pytest.mark.parametrize(("variant", "n_jobs"), [("auto", 2), ("auto", -1), ("filters", 4)])
def test_every_output_is_the_same_whatever_n_jobs(
    gated, one_at_a_time, tmp_path, close_figures, variant, n_jobs
):
    want = one_at_a_time[variant]
    assert any(c is DataNuggetWarning and "Returning original data" in m for c, m in want[2])
    settings = ClusterSettings(**SMALL, **VARIANTS[variant], n_jobs=n_jobs)
    assert_same_run(_run(gated, tmp_path / "out", settings), want)
    assert not _flow_threads()


@pytest.mark.parametrize("share", [None, FLOW_MEMORY_SHARE / 2])
def test_the_runs_memory_share_reaches_every_pass_and_changes_no_output(
    gated, one_at_a_time, tmp_path, monkeypatch, close_figures, share
):
    """Each pass admits its files at once within memory_share of the memory free: the command's
    FLOW_MEMORY_SHARE by default, half of it from a backend that runs two runs at once. It sets
    only how many files run at once, so the outputs are the same bits."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    asked = []

    def budget(s):
        asked.append(s)
        return math.inf

    monkeypatch.setattr(perfile, "memory_budget", budget)
    kw = {} if share is None else {"memory_share": share}
    got = _run(gated, tmp_path / "out", ClusterSettings(**SMALL, n_jobs=-1), **kw)
    # the default channels' check, auto's tally, the Scale stage and the nuggets: one probe each
    assert asked == [FLOW_MEMORY_SHARE if share is None else share] * 4
    assert_same_run(got, one_at_a_time["auto"])


@pytest.mark.parametrize("share", [0, -0.5, 1.5, math.nan])
def test_a_memory_share_outside_0_to_1_is_refused(gated, tmp_path, share):
    with pytest.raises(ValueError, match="memory_share"):
        cluster_stage(gated, CHOSEN, tmp_path, ClusterSettings(**SMALL), memory_share=share)


def test_files_finishing_in_any_order_change_nothing(
    gated, one_at_a_time, tmp_path, monkeypatch, close_figures
):
    """Each of the first three files waits for the nuggets of the file after it, so the first four,
    which run at once, finish last to first on a runner of any speed; the results still merge in
    file order."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    local, finished, real = threading.local(), [], clustering.create_dn
    made = [threading.Event() for _ in NAMES]

    def read(path):
        local.i = NAMES.index(Path(path).name)
        return _read(path)

    def create_dn(x, **kwargs):
        if local.i < 3:
            assert made[local.i + 1].wait(60)
        dn = real(x, **kwargs)
        finished.append(local.i)
        made[local.i].set()
        return dn

    monkeypatch.setattr(clustering, "create_dn", create_dn)
    settings = ClusterSettings(**SMALL, n_jobs=4)
    assert_same_run(_run(gated, tmp_path / "out", settings, read), one_at_a_time["auto"])
    assert sorted(finished) == list(range(len(NAMES)))
    assert [i for i in finished if i < 4] == [3, 2, 1, 0]


@pytest.mark.parametrize(
    ("n_jobs", "inner", "threaded"), [(1, 1, False), (2, 1, True), (8, 1, True), (-1, 4, True)]
)
def test_each_files_create_dn_gets_its_share_of_n_jobs(gated, monkeypatch, n_jobs, inner, threaded):
    """With 20 cores: n_jobs 1 makes each file's nuggets on the calling thread with one job, as
    before; 2 runs two files at once with one each; 8 five, one each; -1 five, four each."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    seen, real = [], clustering.create_dn

    def create_dn(x, **kwargs):
        seen.append((kwargs["n_jobs"], threading.current_thread().name))
        return real(x, **kwargs)

    monkeypatch.setattr(clustering, "create_dn", create_dn)
    settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=n_jobs)
    pipeline.make_nuggets(gated, CHOSEN, CHANNELS, settings, read=read_202)
    assert [j for j, _ in seen] == [inner] * len(NAMES)
    on_workers = {name.startswith(FLOW_THREAD_PREFIX) for _, name in seen}
    assert on_workers == {threaded}


@pytest.mark.parametrize(
    ("n_jobs", "at_once", "inner"), [(1, 1, 1), (2, 2, 1), (8, 5, 1), (-1, 5, 4)]
)
def test_the_nuggets_pass_first_says_how_many_files_run_at_once(
    gated, monkeypatch, n_jobs, at_once, inner
):
    """With 20 cores, as above: make_nuggets's first event comes on the calling thread before the
    kernels are compiled and before any file is read. It is "nuggets" with file None and an empty
    message, so the command prints nothing for it and its output stays the same whatever --jobs,
    and its data is the files the pass reads, file_workers' files at once and each one's n_jobs,
    for a backend to show while the files run."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    seen, caller, real = [], threading.get_ident(), clustering._compile_kernels

    def compile_kernels(settings):
        seen.append(("warm", threading.get_ident()))
        real(settings)

    def read(path):
        seen.append(("read", Path(path).name))
        return read_202(path)

    def on_event(e):
        seen.append((e, threading.get_ident()))

    monkeypatch.setattr(clustering, "_compile_kernels", compile_kernels)
    settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=n_jobs)
    pipeline.make_nuggets(gated, CHOSEN, CHANNELS, settings, read=read, on_event=on_event)
    plan = {"files": len(NAMES), "at_once": at_once, "n_jobs": inner}
    assert seen[0] == (StageEvent("nuggets", None, len(NAMES), "", plan), caller)
    warmed = [x for x in seen if x[0] == "warm"]
    assert warmed == ([("warm", caller)] if at_once > 1 else [])
    assert seen[1][0] == ("warm" if at_once > 1 else "read")
    events = [x for x in seen if isinstance(x[0], StageEvent)]
    assert [(e.file, t) for e, t in events] == [(f, caller) for f in (None, 1, 2, 3, 4, 5)]


def test_no_more_files_than_at_once_are_read_and_held(gated, monkeypatch):
    """n_jobs 3: each pass reads every file once, and no more than three files' cells are held
    at any moment, as each file is read only when one before it is done with."""
    monkeypatch.setattr(perfile, "cores", lambda: 20)
    lock, held, reads = threading.Lock(), {"now": 0, "peak": 0}, []
    real_kept, real_dn = perfile._kept_cells, clustering.create_dn
    met, calls = threading.Barrier(3, timeout=60), []

    def freed():
        with lock:
            held["now"] -= 1

    def kept_cells(sample, *args, **kwargs):
        x, rows = real_kept(sample, *args, **kwargs)
        with lock:
            held["now"] += 1
            held["peak"] = max(held["peak"], held["now"])
            reads.append(sample["path"].name)
        weakref.finalize(x, freed)
        return x, rows

    def create_dn(x, **kwargs):
        with lock:
            calls.append(1)
            first = len(calls) <= 3
        if first:  # the first three files are held at once, on a runner of any speed
            met.wait()
        return real_dn(x, **kwargs)

    monkeypatch.setattr(perfile, "_kept_cells", kept_cells)
    monkeypatch.setattr(clustering, "create_dn", create_dn)
    settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=3)
    scaling = pipeline.pooled_scaling(gated, CHOSEN, CHANNELS, settings, read=read_202)
    pipeline.make_nuggets(gated, CHOSEN, CHANNELS, settings, read=read_202, scaling=scaling)
    assert sorted(reads) == sorted(NAMES * 2)
    assert held == {"now": 0, "peak": 3}


def _interleaved(gated, n_jobs, read):
    """make_nuggets's events and warnings, in the order the caller saw them."""
    log = []
    settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=n_jobs)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")

        def on_event(e):
            log.extend(str(w.message) for w in caught)
            caught.clear()
            log.append(f"event {e.file}")

        pipeline.make_nuggets(gated, CHOSEN, CHANNELS, settings, read=read, on_event=on_event)
        log.extend(str(w.message) for w in caught)
    return log


def test_a_kernel_compiled_on_first_call_moves_no_warning(gated, monkeypatch):
    """numba compiles a kernel on its first call in a process (a cold cache, as on a first run or
    where the cache can't be written), and it compiles under warnings.catch_warnings, which
    before 3.14 swaps the process's showwarning while it compiles: a warning another file raises
    meanwhile would be re-raised on the compiling thread, at that file's turn. Here the first
    create_dn call in the run compiles as numba does, under numba's own WarningsFixer, while
    b.fcs is read and warns; with files at once the events and warnings still come as one at a
    time, since the kernels are compiled on the calling thread before any file starts."""
    from numba.core.errors import NumbaWarning, WarningsFixer

    real, cold, lock = datanuggets.create_dn, [True], threading.Lock()

    def create_dn(*args, **kwargs):
        with lock:
            compiling, cold[0] = cold[0], False
        if compiling:
            fixer = WarningsFixer(NumbaWarning)
            with fixer, fixer.catch_warnings():
                time.sleep(0.6)  # b.fcs warns meanwhile
        return real(*args, **kwargs)

    def read(path):
        if Path(path).name == "b.fcs":
            time.sleep(0.3)
        return _read(path)

    monkeypatch.setattr(perfile, "cores", lambda: 20)
    monkeypatch.setattr(datanuggets, "create_dn", create_dn)
    monkeypatch.setattr(clustering, "create_dn", create_dn)
    one = _interleaved(gated, 1, read)
    cold[0] = True
    assert _interleaved(gated, -1, read) == one
    assert one.index("b.fcs was read") > one.index("event 1")


def _unnamed(path):
    """_read without its warning."""
    return _events(Path(path).name)


def test_check_is_asked_before_each_file_whatever_n_jobs(gated):
    """A backend's cancel check reaches every pass, one file at a time too, where it is asked
    before each file is read."""

    def asked(n_jobs):
        calls = []
        settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=n_jobs)
        pipeline.pooled_scaling(
            gated, CHOSEN, CHANNELS, settings, read=_unnamed, check=lambda: calls.append(1)
        )
        return len(calls)

    assert asked(1) == len(NAMES)
    assert asked(4) >= len(NAMES)


def test_events_come_on_the_calling_thread_in_file_order(gated, tmp_path, close_figures):
    seen, caller = [], threading.get_ident()
    settings = ClusterSettings(**SMALL, n_jobs=4)
    cluster_stage(
        gated,
        CHOSEN,
        tmp_path,
        settings,
        read=_read,
        on_event=lambda e: seen.append((threading.get_ident(), e.stage, e.file)),
    )
    assert {t for t, _, _ in seen} == {caller}
    for stage in ("channels", "cofactor", "scale", "nuggets"):
        assert [f for _, s, f in seen if s == stage and f] == [1, 2, 3, 4, 5], stage


def test_a_handler_that_raises_leaves_no_thread_and_starts_no_more_files(
    gated, tmp_path, monkeypatch
):
    """Raised at file 2's nuggets with two files at once, while files 3 and 4, which took the free
    slots, are still making theirs: they finish, every thread is joined before the exception
    comes out, and file 5 is never read (file 4, given file 1's slot, may start before the
    handler raises or be stopped before it reads)."""
    reads, release, local, real = [], threading.Event(), threading.local(), clustering.create_dn

    def read(path):
        local.i = NAMES.index(Path(path).name)
        reads.append(Path(path).name)
        return _read(path)

    def create_dn(x, **kwargs):
        if local.i >= 2:
            release.wait(10)  # held until the handler raises
        return real(x, **kwargs)

    def on_event(e):
        if e.stage == "nuggets" and e.file == 2:
            release.set()
            raise _Stop

    monkeypatch.setattr(clustering, "create_dn", create_dn)
    kw = {"cofactor": 6000.0, "standardize": False, "channels": tuple(CHANNELS)}  # one pass
    settings = ClusterSettings(**SMALL, **kw, n_jobs=2)
    with pytest.raises(_Stop):
        cluster_stage(gated, CHOSEN, tmp_path, settings, read=read, on_event=on_event)
    assert not _flow_threads()
    assert sorted(reads) in (["a.fcs", "b.fcs", "c.fcs"], ["a.fcs", "b.fcs", "c.fcs", "d.fcs"])


def _nan_in(*bad):
    """_read with NaN in every 7th event of FJComp-BV510-A in the files bad, the first of them
    slowest, so a later one fails first."""

    def read(path):
        name = Path(path).name
        events, pnn, pns = _read(path)
        if name in bad:
            time.sleep(0.3 if name == bad[0] else 0.0)
            events[::7, 3] = float("nan")
        return events, pnn, pns

    return read


def _unreadable(*bad):
    def read(path):
        name = Path(path).name
        if name in bad:
            time.sleep(0.3 if name == bad[0] else 0.0)
            raise OSError(f"{name} can't be read")
        return _read(path)

    return read


@pytest.mark.parametrize(
    ("read", "kw"),
    [
        (_nan_in("c.fcs", "e.fcs"), {"channels": tuple(CHANNELS)}),  # named, so refused
        (_unreadable("c.fcs", "e.fcs"), {}),
    ],
    ids=["nan", "oserror"],
)
def test_the_lowest_numbered_failing_file_stops_the_run_with_its_error(gated, tmp_path, read, kw):
    """c.fcs fails after e.fcs does, and its error is the run's, as one at a time it would be,
    with the same message and parameter."""
    errors = []
    for n_jobs in (1, 4):
        settings = ClusterSettings(**SMALL, **kw, n_jobs=n_jobs)
        (tmp_path / str(n_jobs)).mkdir()
        with pytest.raises((FlowError, OSError)) as e:
            cluster_stage(gated, CHOSEN, tmp_path / str(n_jobs), settings, read=read)
        errors.append((type(e.value), str(e.value), getattr(e.value, "param", None)))
        assert not _flow_threads()
    assert errors[0] == errors[1]
    assert "c.fcs" in errors[0][1]


def _cli(tmp_path, capsys, jobs):
    """datanuggets-flow on the five files with --jobs jobs: what it printed, its folder named OUT,
    and the files it wrote (a one-shot run writes no run.json)."""
    folder, out = tmp_path / "in", tmp_path / f"out{jobs}"
    folder.mkdir(exist_ok=True)
    for name in NAMES:
        (folder / name).write_bytes(b"")
    argv = [str(folder), "--pops", POPS, "--no-show", "--out", str(out), "--jobs", jobs]
    argv += ["--dn-num1", "3000", "--dn-num2", "40", "--k", "4", "--no-tsne"]
    pick.main(argv)
    printed = capsys.readouterr()
    files = {p.name: p.read_bytes() for p in out.iterdir()}
    return printed.out.replace(str(out.resolve()), "OUT"), set(printed.err.splitlines()), files


def test_the_cli_prints_and_writes_the_same_whatever_jobs(
    tmp_path, monkeypatch, capsys, close_figures
):
    """Through the CLI's own reader, which prints a spillover warning as a line of the run's output
    as each file is read: with several files at once the lines come in the same order, so the
    output is the same as one at a time. Other warnings go to stderr as they did."""

    def read(path):
        name = Path(path).name
        warnings.warn(f"{name} has a spillover matrix", DataNuggetWarning, stacklevel=2)
        warnings.warn(f"{name} came from another instrument", UserWarning, stacklevel=2)
        return _events(name)

    monkeypatch.setattr(pipeline, "read_fcs", read)
    monkeypatch.setattr(pipeline, "read_ranges", lambda path: ([], []))
    one = _cli(tmp_path, capsys, "1")
    several = _cli(tmp_path, capsys, "4")
    assert one[0].count("warning: c.fcs has a spillover matrix") > 1
    assert several == one


def test_printed_warnings_puts_showwarning_back():
    """With context-aware warnings (3.14) catch_warnings doesn't put showwarning back itself."""
    before = warnings.showwarning
    with pick._printed_warnings():
        assert warnings.showwarning is not before
    assert warnings.showwarning is before
    with pytest.raises(_Stop), pick._printed_warnings():
        raise _Stop
    assert warnings.showwarning is before


def test_pooled_scaling_is_the_same_bits_whatever_n_jobs(gated):
    """Each file's moments are found at once, but merged in file order, as Chan's update in
    float64 depends on the order."""

    def scaling(n_jobs):
        settings = ClusterSettings(**SMALL, cofactor=6000.0, n_jobs=n_jobs)
        return pipeline.pooled_scaling(
            gated, CHOSEN, CHANNELS, settings, read=lambda path: _events(Path(path).name)
        )

    want = scaling(1)
    for n_jobs in (2, -1):
        got = scaling(n_jobs)
        for name in ("mean", "sd", "skew"):
            assert getattr(got, name).tobytes() == getattr(want, name).tobytes(), (n_jobs, name)
        assert (got.cells, got.files) == (want.cells, want.files)
        assert want.files == len(NAMES)
