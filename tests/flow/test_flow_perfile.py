"""The scheduler the clustering passes read their files through (_pipeline.perfile): how n_jobs
splits into files at once and each file's create_dn threads, within the memory free; the results
handed back in file order whatever order the files finish in, on the calling thread; at most the
cap's worth running at once, each started only when a slot is free; the lowest-numbered failure
raised; a closed or cancelled pass that starts nothing more and leaves no thread behind; and each
file's warnings replayed at its turn. The jobs here are stand-ins that sleep, fail or warn on cue,
as the timing is what is tested; tests/flow/test_flow_concurrency.py runs the passes on real
events."""

import contextvars
import os
import subprocess
import sys
import threading
import time
import warnings
from contextlib import closing
from pathlib import Path

import pytest
from datanuggets import DataNuggetWarning

from datanuggets_flow._defaults import FLOW_MEMORY_SHARE, FLOW_THREAD_PREFIX
from datanuggets_flow._pipeline import perfile
from datanuggets_flow.exceptions import FlowError

GB = 2**30
CHILD = "DN_PERFILE_CONTEXT_AWARE"  # set in the child run of the context-aware test


def _flow_threads():
    return [t for t in threading.enumerate() if t.name.startswith(FLOW_THREAD_PREFIX)]


@pytest.fixture
def twenty(monkeypatch):
    monkeypatch.setattr(perfile, "cores", lambda: 20)


@pytest.mark.parametrize(
    ("n_jobs", "files", "want"),
    [
        (1, 5, (1, 1)),  # one at a time, as before
        (-1, 1, (1, -1)),  # one file: create_dn gets every core, as before
        (-1, 4, (4, 5)),
        (8, 3, (3, 2)),
        (2, 10, (2, 1)),
        (3, 0, (1, 3)),
        (32, 40, (20, 1)),  # never more files at once than cores, however many jobs
    ],
)
def test_file_workers_splits_the_cores(twenty, n_jobs, files, want):
    assert perfile.file_workers(n_jobs, files) == want


def test_file_workers_keeps_the_files_at_once_within_the_memory_budget(twenty):
    def cost(inner):  # the largest file's peak, which grows with its create_dn threads
        return GB + inner * GB // 10

    # four at once would hold 4 x 1.5 GB; three hold 3 x 1.6 GB
    assert perfile.file_workers(-1, 4, cost, 5 * GB) == (3, 6)
    # a file larger than the budget still runs, alone and with every core, as before
    assert perfile.file_workers(-1, 4, cost, GB // 2) == (1, -1)
    assert perfile.file_workers(-1, 4, cost, 100 * GB) == (4, 5)


def test_file_workers_probes_memory_only_when_files_could_run_at_once(twenty, monkeypatch):
    probes = []

    def budget(share):
        probes.append(share)
        return 5 * GB

    monkeypatch.setattr(perfile, "memory_budget", budget)
    assert perfile.file_workers(1, 4, lambda inner: GB) == (1, 1)
    assert perfile.file_workers(-1, 1, lambda inner: GB) == (1, -1)
    assert probes == []
    assert perfile.file_workers(-1, 4, lambda inner: 2 * GB) == (2, 10)
    assert probes == [FLOW_MEMORY_SHARE]


def test_memory_that_cant_be_read_runs_one_file_at_a_time(twenty, monkeypatch):
    """Where the memory free can't be read, the files run one at a time, with every core, as
    before files ran at once, rather than as many as the cores allow however large they are."""
    monkeypatch.setattr(perfile, "memory_budget", lambda share: None)
    assert perfile.file_workers(-1, 8, lambda inner: GB) == (1, -1)
    assert perfile.file_workers(4, 8, lambda inner: GB) == (1, 4)


def test_two_runs_at_once_each_get_half_the_memory_share(twenty, monkeypatch):
    """One run (the command) may fill FLOW_MEMORY_SHARE of the memory free with its files at
    once. A backend that runs two at once gives each half of it, so the budget halves and fewer
    files fit: together the two stay within FLOW_MEMORY_SHARE."""
    monkeypatch.setattr(perfile, "available_memory", lambda: 10 * GB)
    assert perfile.memory_budget() == int(FLOW_MEMORY_SHARE * 10 * GB)
    assert perfile.memory_budget(FLOW_MEMORY_SHARE / 2) == int(FLOW_MEMORY_SHARE / 2 * 10 * GB)
    assert perfile.memory_budget(FLOW_MEMORY_SHARE / 2) * 2 <= perfile.memory_budget()
    # 2 GB a file: 8 GB holds four at once, 4 GB two
    assert perfile.file_workers(-1, 4, lambda inner: 2 * GB) == (4, 5)
    assert perfile.file_workers(-1, 4, lambda inner: 2 * GB, share=FLOW_MEMORY_SHARE / 2) == (
        2,
        10,
    )


def test_available_memory_reads_this_machine():
    free = perfile.available_memory()
    if os.name == "nt" or sys.platform == "darwin" or Path("/proc/meminfo").exists():
        assert isinstance(free, int) and free > 0
    else:  # another system: no reading, and one file at a time
        assert free is None or free > 0


@pytest.mark.parametrize(
    ("read", "want"),
    [
        ({"hw.memsize": 16 * GB, "kern.memorystatus_level": 51}, 16 * GB * 51 // 100),
        ({"hw.memsize": 16 * GB, "kern.memorystatus_level": 0}, 0),
        ({"hw.memsize": 16 * GB}, None),  # no level: not read
        ({"kern.memorystatus_level": 51}, None),
        ({"hw.memsize": 16 * GB, "kern.memorystatus_level": 101}, None),
    ],
)
def test_macos_memory_free_is_the_kernels_free_share_of_its_memory(read, want):
    """macOS's reading: hw.memsize times kern.memorystatus_level, the percentage of memory the
    kernel counts as free (memory_pressure's "System-wide memory free percentage")."""
    assert perfile._from_sysctl(read.get) == want


def test_ordered_results_runs_inline_with_one_worker():
    """One worker is the loop as it always was: no thread, and each file's work only when the
    caller asks for it, so file 2 is read after file 1's result is handled."""
    log, names = [], set()
    before = threading.active_count()

    def job(i):
        def run(stop):
            log.append(f"job{i}")
            names.add(threading.current_thread().name)
            assert not stop() and not perfile.relaying()
            return i

        return run

    for r in perfile.ordered_results([job(0), None, job(2)], 1):
        log.append(f"yield{r}")
        assert threading.active_count() == before and not _flow_threads()
    assert log == ["job0", "yield0", "yieldNone", "job2", "yield2"]
    assert names == {threading.current_thread().name}


def test_check_is_asked_before_each_job_with_one_worker():
    """One at a time, check is asked before each file is read, so a cancel takes between files
    even when the handler doesn't check, and a file after it never starts."""
    log = []

    def check():
        log.append("check")
        if log.count("check") == 2:
            raise _Cancelled

    def job(i):
        def run(stop):
            log.append(f"job{i}")
            return i

        return run

    got = []
    with pytest.raises(_Cancelled):
        got.extend(perfile.ordered_results([job(0), None, job(2), job(3)], 1, check=check))
    assert got == [0, None]
    assert log == ["check", "job0", "check"]


def test_ordered_results_yields_in_index_order_when_later_jobs_finish_first():
    n, finished, caller = 5, [], threading.get_ident()
    done = [threading.Event() for _ in range(n)]

    def job(i):
        def run(stop):
            if i + 1 < n:  # each job waits for the one after it
                assert done[i + 1].wait(60)
            finished.append(i)
            done[i].set()
            return i

        return run

    got = []
    for r in perfile.ordered_results([job(i) for i in range(n)], n):
        assert threading.get_ident() == caller
        got.append(r)
    assert got == list(range(n))
    assert finished == list(reversed(range(n)))
    assert not _flow_threads()


def test_at_most_workers_jobs_run_at_once_and_each_starts_when_a_slot_frees():
    lock, gauge, started, ended = threading.Lock(), {"now": 0, "peak": 0}, {}, {}
    met = threading.Barrier(3, timeout=60)

    def job(i):
        def run(stop):
            with lock:
                gauge["now"] += 1
                gauge["peak"] = max(gauge["peak"], gauge["now"])
                started[i] = time.perf_counter()
            if i < 3:  # the first three run at once, on a runner of any speed
                met.wait()
            time.sleep(0.03 * (1 + i % 3))
            with lock:
                gauge["now"] -= 1
                ended[i] = time.perf_counter()
            return i

        return run

    assert list(perfile.ordered_results([job(i) for i in range(8)], 3)) == list(range(8))
    assert gauge["peak"] == 3
    for k in range(3, 8):  # job k starts only once an earlier one has ended
        assert any(ended[j] <= started[k] for j in range(k))


def _timed(started, i, sleep=0.0, error=None):
    def run(stop):
        started.append(i)
        time.sleep(sleep)
        if error is not None:
            raise error
        return i

    return run


def test_the_lowest_failing_job_error_wins():
    """File 3 fails at once and file 1 later: the run hands over file 0, then raises file 1's
    own error, as one at a time would, and starts nothing above the first failure it sees.
    File 0 ends only once file 3's thread has, so file 3 has failed before file 0 frees a slot,
    on a runner of any speed."""
    started, got = [], []
    late, early = FlowError("a {param}", "seed"), FlowError("b {param}", "dn_num2")
    three = f"{FLOW_THREAD_PREFIX}_3"

    def first(stop):
        started.append(0)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (
            3 not in started or any(t.name == three for t in threading.enumerate())
        ):
            time.sleep(0.01)
        return 0

    jobs = [first, _timed(started, 1, 0.3, late), _timed(started, 2, 0.4)]
    jobs += [_timed(started, 3, 0.0, early), *(_timed(started, i) for i in range(4, 8))]
    with pytest.raises(FlowError) as e:
        got.extend(perfile.ordered_results(jobs, 4))
    assert e.value is late and str(e.value) == "a seed" and e.value.param == "seed"
    assert got == [0]
    assert sorted(started) == [0, 1, 2, 3]
    assert not _flow_threads()


def test_a_later_failure_waits_for_every_file_before_it():
    started, got, error = [], [], OSError("file 5 is unreadable")
    jobs = [_timed(started, i, 0.05) for i in range(5)]
    jobs += [_timed(started, 5, 0.0, error), _timed(started, 6), _timed(started, 7)]
    with pytest.raises(OSError) as e:
        got.extend(perfile.ordered_results(jobs, 3))
    assert e.value is error
    assert got == [0, 1, 2, 3, 4]


def test_a_failure_stops_the_files_after_it_at_their_checkpoint():
    """Files above a failure the run has seen are told to stop, so they don't go on to their
    create_dn; files below it carry on, as the run needs them. File 1 fails once file 2 has
    started, so file 2 is running when the failure is seen. File 2 waits up to 5 s to be told
    and notes what it was told before file 0 may go on, so the test needs no timer and holds on
    a slow runner, and file 0, which the run still needs, can't end the run first."""
    gate, seen, two = threading.Event(), {}, threading.Event()

    def slow(i):
        def run(stop):
            if i == 2:
                two.set()
                deadline = time.monotonic() + 5
                while not stop() and time.monotonic() < deadline:
                    time.sleep(0.01)
                seen[i] = stop()
                gate.set()
            else:
                gate.wait(10)
                seen[i] = stop()
            if seen[i]:
                raise perfile.Abandoned
            return i

        return run

    def fail(stop):
        two.wait(5)
        raise ValueError("file 1")

    got = []
    with pytest.raises(ValueError, match="file 1"):
        got.extend(perfile.ordered_results([slow(0), fail, slow(2)], 3))
    assert got == [0]
    assert seen == {0: False, 2: True}
    assert not _flow_threads()


def test_closing_the_generator_aborts_joins_and_never_starts_pending():
    """What a raising on_event does to a pass: the files running stop at their next checkpoint,
    no file after them starts, and every thread is joined before close returns."""
    started, stopped = [], []

    def job(i):
        def run(stop):
            started.append(i)
            if i == 0:
                return i
            while not stop():
                time.sleep(0.01)
            stopped.append(i)
            raise perfile.Abandoned

        return run

    gen = perfile.ordered_results([job(i) for i in range(10)], 2)
    assert next(gen) == 0
    deadline = time.monotonic() + 60
    while len(started) < 3 and time.monotonic() < deadline:  # both files after it are running
        time.sleep(0.01)
    gen.close()
    assert not _flow_threads()
    assert sorted(started) == [0, 1, 2]
    assert sorted(stopped) == [1, 2]


class _Cancelled(Exception):
    pass


def test_check_stops_the_run_between_events():
    """A backend's cancel check, asked while the head file runs and before its event: once it
    raises, no file starts, the running ones are joined and its exception comes out."""
    asked, started = threading.Event(), []

    def check():
        if asked.is_set():
            raise _Cancelled

    def job(i):
        def run(stop):
            started.append(i)
            if i == 0:
                time.sleep(0.02)
                asked.set()
                time.sleep(0.5)
            else:
                time.sleep(0.3)
            return i

        return run

    t0 = time.perf_counter()
    with pytest.raises(_Cancelled):
        for _ in perfile.ordered_results([job(i) for i in range(8)], 2, check=check):
            pytest.fail("the head file's result was handed over after the cancel")
    assert set(started) <= {0, 1} and 0 in started
    assert not _flow_threads()
    assert time.perf_counter() - t0 < 2


def _held(release, started):
    def job(i):
        def run(stop):
            started.append(i)
            release.wait(10)
            return i

        return run

    return job


def _wait_for_flow_threads_to_end():
    deadline = time.perf_counter() + 10
    while _flow_threads() and time.perf_counter() < deadline:
        time.sleep(0.01)
    assert not _flow_threads()


def test_a_ctrl_c_while_a_pass_waits_comes_out_at_once():
    """A KeyboardInterrupt raised while the pass waits for its files (here from check, as a
    Ctrl+C lands on the waiting thread) comes out without waiting for the files running, as one
    file at a time it did. Their threads are daemons, which the process's exit doesn't wait for,
    told to stop; they end once their work does, and no file after them starts."""
    release, started = threading.Event(), []
    job = _held(release, started)

    def check():
        if len(started) == 2:  # both files at once are running
            raise KeyboardInterrupt

    t0 = time.perf_counter()
    try:
        with pytest.raises(KeyboardInterrupt):
            list(perfile.ordered_results([job(i) for i in range(6)], 2, check=check))
        assert time.perf_counter() - t0 < 2
        assert _flow_threads() and all(t.daemon for t in _flow_threads())
    finally:
        release.set()
    _wait_for_flow_threads_to_end()
    assert sorted(started) == [0, 1]


def test_a_ctrl_c_in_the_caller_comes_out_at_once():
    """The same when the KeyboardInterrupt lands in the caller, between results, and closes the
    pass on its way out: the files running aren't waited for, and none after them starts."""
    release, started = threading.Event(), []
    job = _held(release, started)

    def first(stop):
        started.append(0)
        return 0

    t0 = time.perf_counter()
    try:
        with pytest.raises(KeyboardInterrupt):
            jobs = [first, *(job(i) for i in range(1, 6))]
            with closing(perfile.ordered_results(jobs, 2)) as results:
                for _ in results:
                    raise KeyboardInterrupt
        assert time.perf_counter() - t0 < 2
        assert _flow_threads() and all(t.daemon for t in _flow_threads())
    finally:
        release.set()
    _wait_for_flow_threads_to_end()
    assert {0, 1} <= set(started) <= {0, 1, 2}  # 2 took file 0's slot as its result came out


def _warns(i, n):
    def run(stop):
        time.sleep(0.05 * (n - i))  # the last file finishes first
        warnings.warn(f"file {i}", DataNuggetWarning, stacklevel=1)
        return i

    return run


def test_the_relay_replays_worker_warnings_in_file_order_and_restores_state():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        before = (warnings.showwarning, list(warnings.filters))
        for r in perfile.ordered_results([_warns(i, 4) for i in range(4)], 4):
            warnings.warn(f"event {r}", DataNuggetWarning, stacklevel=1)
        want = [w for i in range(4) for w in (f"file {i}", f"event {i}")]
        assert [str(w.message) for w in caught] == want
        assert (warnings.showwarning, list(warnings.filters)) == before
        # a run closed early drops the warnings of the files it never handed over
        gen = perfile.ordered_results([_warns(i, 4) for i in range(4)], 4)
        assert next(gen) == 0
        gen.close()
        assert [str(w.message) for w in caught][len(want) :] == ["file 0"]
        assert (warnings.showwarning, list(warnings.filters)) == before


def test_two_overlapping_runs_share_the_relay_and_restore_showwarning():
    """Two passes on threads of one process at once: each gets its own files' warnings in its
    files' order, and showwarning is put back once both are done, whichever ends first."""
    got = {}

    def run(name, n, workers):
        got[name] = []
        for r in perfile.ordered_results([_warns(i, n) for i in range(n)], workers):
            got[name].append(r)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        before = warnings.showwarning
        # each thread in a copy of this context, so its filters are these with context-aware warnings
        runs = (("a", 4, 2), ("b", 6, 3))
        threads = [
            threading.Thread(target=contextvars.copy_context().run, args=(run, *a)) for a in runs
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert warnings.showwarning is before
    assert got == {"a": [0, 1, 2, 3], "b": list(range(6))}
    assert sorted(str(w.message) for w in caught) == sorted(
        [f"file {i}" for i in range(4)] + [f"file {i}" for i in range(6)]
    )
    assert not _flow_threads()


def test_the_caller_error_filter_reaches_a_worker():
    """warnings.simplefilter("error") in the caller turns file 2's warning into its error, as it
    does one at a time: the files before it come out, then the warning is raised."""

    def job(i):
        def run(stop):
            if i == 2:
                warnings.warn("spillover", DataNuggetWarning, stacklevel=1)
            return i

        return run

    for workers in (1, 4):
        got = []
        with warnings.catch_warnings():
            warnings.simplefilter("error", DataNuggetWarning)
            with pytest.raises(DataNuggetWarning, match="spillover"):
                got.extend(perfile.ordered_results([job(i) for i in range(4)], workers))
        assert got == [0, 1], workers


def test_a_reader_can_hold_its_warnings_back_and_defer_lines():
    """pick.read_fcs's way on a worker: what it captures stays out of the replay, and what it
    defers comes back at the file's turn in the order deferred."""
    printed = []

    def job(i):
        def run(stop):
            assert perfile.relaying()
            with perfile.captured() as caught:
                warnings.warn(f"read {i}", DataNuggetWarning, stacklevel=1)
            perfile.defer(lambda: printed.append(f"line {caught[0][0]}"))
            perfile.defer(caught[0])
            return i

        return run

    with warnings.catch_warnings(record=True) as shown:
        warnings.simplefilter("always")
        assert list(perfile.ordered_results([job(i) for i in range(3)], 3)) == [0, 1, 2]
    assert printed == [f"line read {i}" for i in range(3)]
    assert [str(w.message) for w in shown] == [f"read {i}" for i in range(3)]
    assert not perfile.relaying()


@pytest.mark.skipif(sys.version_info < (3, 14), reason="context-aware warnings came in 3.14")
@pytest.mark.skipif(bool(os.environ.get(CHILD)), reason="the child run itself")
def test_the_warning_tests_hold_with_context_aware_warnings():
    """With -X context_aware_warnings=1 (the default on free-threaded builds) each file's work
    runs in a copy of the caller's context, so its filters reach the worker, and the CLI prints
    the same lines whatever --jobs and puts showwarning back after."""
    tests = "replays or overlapping or reaches_a_worker or defer_lines"
    tests += " or puts_showwarning_back or prints_and_writes_the_same"
    files = [__file__, str(Path(__file__).with_name("test_flow_concurrency.py"))]
    run = subprocess.run(
        [sys.executable, "-X", "context_aware_warnings=1", "-m", "pytest", "-q"]
        + ["-p", "no:cacheprovider", "-k", tests, *files],
        capture_output=True,
        text=True,
        env={**os.environ, CHILD: "1"},
        check=False,
        timeout=300,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "6 passed" in run.stdout
