"""Each clustering pass's files: a file's kept cells read from it (_kept_cells), and the pass over
the files (_each_file), which reads and works on several at once. ordered_results runs a job per
file on up to file_workers' worth of threads, each file read only when its job starts, and hands
the results back on the calling thread in file order, whatever order the files finish in, so a
pass merges them as reading them one at a time would and gives the same bits. A warning a file's
job raises is held and shown at the file's turn, and the lowest-numbered file that fails stops
the run with its own error. How many files run at once comes from n_jobs, the cores and the
run's share of the memory free (file_workers), one at a time where that can't be read."""

from __future__ import annotations

import contextvars
import math
import os
import sys
import threading
import traceback
import warnings
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import closing, contextmanager
from functools import partial
from typing import TYPE_CHECKING, Any

import numpy as np

from datanuggets_flow._defaults import (
    DN_CHUNK,
    FLOW_MEMORY_SHARE,
    FLOW_READ_PEAK,
    FLOW_THREAD_PREFIX,
    FLOW_WAIT_S,
)
from datanuggets_flow._pipeline.records import Reader
from datanuggets_flow._pipeline.selection import pick_events
from datanuggets_flow.exceptions import FlowError

if TYPE_CHECKING:
    from datanuggets.filters import RowFilter

    from datanuggets_flow.settings import ClusterSettings

MIN_KEPT_EVENTS = 2  # create_dn needs two rows; a file keeping fewer is left out
Job = Callable[[Callable[[], bool]], Any]  # a file's work, given the stop it checks
Unit = Callable[[int, np.ndarray, np.ndarray, int], Any]  # a pass's work on a file's cells


def cores() -> int:
    """The cores this process may use, as joblib counts them for n_jobs -1 (its CPU affinity and
    any container quota), or as the OS does when joblib can't be imported."""
    try:
        from joblib import cpu_count

        return max(1, int(cpu_count()))
    except ImportError:  # joblib comes with datanuggets and scikit-learn: a damaged install
        count = getattr(os, "process_cpu_count", os.cpu_count)()
        return max(1, count or 1)


def _from_sysctl(read: Callable[[str], int | None]) -> int | None:
    """macOS's memory free, from read(name), a sysctl's value: hw.memsize times
    kern.memorystatus_level, the percentage of memory the kernel counts as free (memory_pressure's
    "System-wide memory free percentage"); None when either can't be read."""
    total, level = read("hw.memsize"), read("kern.memorystatus_level")
    if not total or level is None or not 0 <= level <= 100:
        return None
    return total * level // 100


def _sysctl(name: str) -> int | None:
    """A numeric sysctl's value on macOS, or None."""
    import ctypes
    import ctypes.util

    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
        value, size = ctypes.c_uint64(0), ctypes.c_size_t(8)  # a 4-byte value fills the low half
        ok = libc.sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0)
    except (OSError, AttributeError):
        return None
    return int(value.value) if ok == 0 else None


def available_memory() -> int | None:
    """The bytes of memory free now: the physical memory available on Windows; on macOS the
    share of memory the kernel counts as free (_from_sysctl); on Linux MemAvailable, or a
    container's memory limit less its use when that is lower; None where it can't be read."""
    if sys.platform == "darwin":
        return _from_sysctl(_sysctl)
    if os.name == "nt":
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong)
                for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "x")
            ]

        status = _Status()
        status.length = ctypes.sizeof(_Status)
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        return int(status.free) if kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
    found = []
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    found.append(int(line.split()[1]) * 1024)
    except (OSError, ValueError, IndexError):
        pass
    v1 = "/sys/fs/cgroup/memory/memory."
    for limit, used in (
        ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),  # cgroup v2
        (v1 + "limit_in_bytes", v1 + "usage_in_bytes"),
    ):
        try:
            with open(limit, encoding="ascii") as a, open(used, encoding="ascii") as b:
                found.append(max(0, int(a.read()) - int(b.read())))
        except (OSError, ValueError):  # no such limit, or "max"
            pass
    return min(found) if found else None


def memory_budget(share: float = FLOW_MEMORY_SHARE) -> int | None:
    """The bytes the files at once may hold: share of available_memory, or None where that can't
    be read. share is FLOW_MEMORY_SHARE for a run on its own; a backend running several at once
    gives each its part of it."""
    free = available_memory()
    return None if free is None else int(share * free)


def file_workers(
    n_jobs: int,
    files: int,
    cost: Callable[[int], float] | None = None,
    budget: float | None = None,
    share: float = FLOW_MEMORY_SHARE,
) -> tuple[int, int]:
    """How a pass shares n_jobs out: (files at once, n_jobs for each one's create_dn). -1 is every
    core, and more files at once than cores or than the files to read never run. With cost, the
    peak bytes of the largest file given its create_dn's n_jobs, as many files run at once as fit
    in budget (memory_budget(share) when it isn't given, read only when files could run at
    once), and one at a time where the memory free can't be read. One file at a time, whether
    n_jobs, the files or the memory allow no more, keeps n_jobs as it is, so a file has every
    core it had before files ran at once."""
    cap = cores() if n_jobs == -1 else n_jobs
    w = min(cap, cores(), files)
    if w > 1 and cost is not None:
        if budget is None:
            budget = memory_budget(share)
        if budget is None:
            w = 1
        while w > 1 and w * cost(cap // w) > budget:
            w -= 1
    return (w, cap // w) if w > 1 else (1, n_jobs)


class Abandoned(Exception):
    """Raised at a job's checkpoint when the run no longer needs the file: the run was closed or
    cancelled, or a lower-numbered file failed."""


_SKIPPED = object()  # what an abandoned job hands back


def _never() -> bool:
    return False


# The warnings relay. warnings.showwarning is process-wide, so while any run has threads it is
# _route, installed once however many runs overlap: a warning raised on a thread working for a
# run goes to that file's list, and any other to the showwarning the relay found. The list is
# replayed on the calling thread at the file's turn. The filters stay the caller's: each job runs
# in a copy of the caller's context, so with context-aware warnings (3.14) they reach it too.
_local = threading.local()
_lock = threading.Lock()
_relay: dict[str, Any] = {"users": 0, "prev": None}


def _route(message, category, filename, lineno, file=None, line=None) -> None:
    sink = getattr(_local, "sink", None)
    if sink is not None:
        sink.append((message, category, filename, lineno, file, line))
    else:
        _relay["prev"](message, category, filename, lineno, file, line)


@contextmanager
def _relaying() -> Iterator[None]:
    with _lock:
        if not _relay["users"]:
            _relay["prev"] = warnings.showwarning
            warnings.showwarning = _route
        _relay["users"] += 1
    try:
        yield
    finally:
        with _lock:
            _relay["users"] -= 1
            if not _relay["users"] and warnings.showwarning is _route:
                warnings.showwarning = _relay["prev"]  # kept, for a thread still holding _route


def _show(item) -> None:
    """A held warning shown as it would have been when raised, or a deferred call made."""
    if callable(item):
        item()
    else:
        (_relay["prev"] if warnings.showwarning is _route else warnings.showwarning)(*item)


def relaying() -> bool:
    """Whether this thread works for a run, so the warnings it raises are held for the file's
    turn."""
    return getattr(_local, "sink", None) is not None


@contextmanager
def captured() -> Iterator[list]:
    """The warnings this thread's block raises, as showwarning's arguments, kept out of the file's
    list, for a caller that shows them its own way (with defer). Only on a thread that is
    relaying."""
    held, _local.sink = _local.sink, []
    try:
        yield _local.sink
    finally:
        _local.sink = held


def defer(item) -> None:
    """item, a warning as showwarning's arguments or a call taking none, put on this file's list,
    so it is shown or made at the file's turn; at once on a thread that isn't relaying."""
    sink = getattr(_local, "sink", None)
    if sink is None:
        _show(item)
    else:
        sink.append(item)


def _call(job: Job, held: list, stop: Callable[[], bool]):
    """job on a worker, its warnings held in held; _SKIPPED when the run no longer needs it. A
    failure's frames are cleared, so its file's events aren't kept while files before it finish."""
    if stop():
        return _SKIPPED
    _local.sink = held
    try:
        return job(stop)
    except Abandoned:
        return _SKIPPED
    except BaseException as e:
        traceback.clear_frames(e.__traceback__)
        raise
    finally:
        _local.sink = None


def _interrupted(e: BaseException) -> bool:
    """Whether e is a KeyboardInterrupt, or the GeneratorExit of a pass closed while one comes out
    of its caller (its __context__, through any passes closed on the way)."""
    while isinstance(e, GeneratorExit) and e.__context__ is not None:
        e = e.__context__
    return isinstance(e, KeyboardInterrupt)


def _start(
    i: int, job: Job, held: list, stop: Callable[[], bool]
) -> tuple[Future, threading.Thread]:
    """job on its own daemon thread, in a copy of the caller's context, its result or error on
    the Future. A daemon, so a Ctrl+C that leaves it running doesn't hold the process's exit."""
    f: Future = Future()
    run = contextvars.copy_context().run

    def target():
        try:
            result = run(_call, job, held, stop)
        except BaseException as e:  # noqa: BLE001 - handed on, as a pool's worker hands any
            f.set_exception(e)
        else:
            f.set_result(result)

    t = threading.Thread(target=target, name=f"{FLOW_THREAD_PREFIX}_{i}", daemon=True)
    t.start()
    return f, t


def ordered_results(
    jobs: Sequence[Job | None],
    workers: int,
    *,
    check: Callable[[], None] | None = None,
) -> Iterator[Any]:
    """Each job's result in index order (None for a job that is None), with up to workers of them
    running at once on threads, each started only when a slot is free and handed back on the
    calling thread. A job is called with stop, which is true once the run no longer needs it, for
    it to raise Abandoned at its checkpoints. The warnings a job raises are shown at its turn,
    before its result or its error. The lowest-numbered job that fails raises its error, after
    every result before it, and no job above a failure the run has seen is started. check, a
    backend's cancel check, is called before each job starts and, while jobs run at once, every
    FLOW_WAIT_S while the calling thread waits, so a cancel or anything check raises stops the
    run between files and within the head file's wait. Closing the iterator, or any exception,
    starts no more jobs, tells the running ones to stop, and waits for them, so no thread is left
    behind; a KeyboardInterrupt (a Ctrl+C) doesn't wait, as one file at a time it never did, and
    the running jobs' daemon threads end once their work does. With one worker each job runs on
    the calling thread when its result is asked for, as a plain loop would, check asked before
    it."""
    if workers <= 1:
        for job in jobs:
            if job is None:
                yield None
                continue
            if check:
                check()
            yield job(_never)
        return
    n = len(jobs)
    abort, cut = threading.Event(), [n]  # cut: the lowest index seen to fail
    futures: dict[int, Future] = {}
    held: dict[int, list] = {}
    threads: list[threading.Thread] = []
    pending = deque(i for i, job in enumerate(jobs) if job is not None)

    def stopper(i):
        return lambda: abort.is_set() or i > cut[0]

    def top_up():
        while True:
            # one look at each job: one that has ended is either seen to fail or not counted,
            # so a failure frees no slot for a job above it, and tells those running to stop
            running = 0
            for i, f in futures.items():
                if not f.done():
                    running += 1
                elif f.exception() is not None:
                    cut[0] = min(cut[0], i)
            if not pending or pending[0] >= cut[0] or running >= workers:
                return
            if check:
                check()
            i = pending.popleft()
            held[i] = []
            futures[i], t = _start(i, jobs[i], held[i], stopper(i))
            threads.append(t)

    interrupted = False
    with _relaying():
        try:
            for i, job in enumerate(jobs):
                if job is None:
                    yield None
                    continue
                top_up()
                while not futures[i].done():
                    running = [f for f in futures.values() if not f.done()]
                    wait(running, timeout=FLOW_WAIT_S, return_when=FIRST_COMPLETED)
                    if check:
                        check()
                    top_up()
                f = futures.pop(i)
                for item in held.pop(i):
                    _show(item)
                result = f.result()
                if result is _SKIPPED:  # only a job above a failure is skipped, and that raised
                    raise RuntimeError(f"job {i} was abandoned while the run needed it")
                top_up()  # the slot it held, filled while the caller takes the result
                yield result
        except BaseException as e:
            interrupted = _interrupted(e)
            raise
        finally:
            abort.set()
            pending.clear()
            futures.clear()
            held.clear()
            if not interrupted:
                for t in threads:
                    t.join()


def _kept_cells(
    sample, rows, channels, cofactor, read, filters: Sequence[RowFilter] = ()
) -> tuple[np.ndarray, np.ndarray]:
    """The rows that pass filters, on the raw events, and their channels, read from the file
    again and transformed as make_nuggets clusters them: arcsinh(x / cofactor), cofactor one
    number or one per channel, or as stored with 0. The file must still have the events and
    channels it was gated with, since the masks choose rows by number."""
    from datanuggets.filters import filter_mask

    name = sample["path"].name
    events, pnn, _ = read(sample["path"])
    if len(events) != sample["n_events"]:
        raise FlowError(
            f"{name} isn't the file that was gated: it has {len(events):,} events, where the gated "
            f"file had {sample['n_events']:,}"
        )
    if list(pnn) != list(sample["pnn"]):
        raise FlowError(
            f"{name} isn't the file that was gated: its channels are {', '.join(pnn)}, where the "
            f"gated file's were {', '.join(sample['pnn'])}"
        )
    if filters:
        raw = events[rows]
        try:
            rows = rows[filter_mask(lambda c: raw[:, pnn.index(c)], filters, len(rows))]
        except ValueError as e:
            raise FlowError(f"{{param}} in {name}: {e}", "row_filters") from None
    x = events[np.ix_(rows, [pnn.index(c) for c in channels])]
    c = np.asarray(cofactor, dtype=float)  # a tuple broadcasts over the channels
    return np.ascontiguousarray(np.arcsinh(x / c) if np.any(c) else x), rows


def _refuse_non_finite(name: str, channels: Sequence[str], x: np.ndarray) -> None:
    """A channel holding NaN or an infinite value among the cells to cluster, as a processed
    file's label column can, refused by name, so every clustering pass stops the same way. Live
    cells reads the same cells and counts NaN instead."""
    bad = [c for c, ok in zip(channels, np.isfinite(x).all(axis=0)) if not ok]
    if bad:
        raise FlowError(
            f"{name} holds values that aren't numbers (NaN or infinite) in {', '.join(bad)} among "
            f"the cells kept; leave {'it' if len(bad) == 1 else 'them'} out of the channels to "
            "cluster"
        )


def _peak(sample: Mapping, kept: int, q: int, settings: ClusterSettings, nuggets: bool):
    """An estimate of the bytes a file's job holds at its peak, given its create_dn's n_jobs: the
    read (FLOW_READ_PEAK times its float64 events, with the cells taken from them), or the work
    on the kept cells (a few copies of them and, for the nuggets, the larger of create_dn's
    distance matrices: one per chunk on each of its threads, of up to DN_CHUNK rows, then one
    over up to dn_num1 centers)."""

    def peak(inner: int) -> float:
        cells = kept * q * 8
        read = FLOW_READ_PEAK * sample["n_events"] * len(sample["pnn"]) * 8 + 2 * cells
        work = 4 * cells
        if nuggets:
            chunks, rows = max(1, math.ceil(kept / DN_CHUNK)), min(kept, DN_CHUNK)
            work += 8 * max(min(inner, chunks) * rows**2, min(kept, settings.dn_num1) ** 2)
        return max(read, work)

    return peak


def _each_file(
    samples: Sequence[Mapping],
    chosen: Sequence[Sequence[int]],
    channels: Sequence[str],
    settings: ClusterSettings,
    read: Reader,
    unit: Unit,
    *,
    refuse: bool = True,
    check: Callable[[], None] | None = None,
    nuggets: bool = False,
    warm: Callable[[], None] | None = None,
    planned: Callable[[int, int, int], None] | None = None,
    memory_share: float = FLOW_MEMORY_SHARE,
) -> Iterator[tuple[int, Mapping, np.ndarray, Any]]:
    """A pass over the files' kept cells after the Transform stage: each file's index, sample,
    the rows kept, and what unit(i, x, rows, n_jobs) made of its cells x, the channels as
    arcsinh(x / cofactor) (as stored with cofactor 0), with n_jobs the file's share of
    settings.n_jobs for its create_dn. Files are read and unit run several at a time
    (file_workers, with nuggets saying the unit makes nuggets, for the memory estimate, within
    memory_share of the memory free), and are
    handed back in file order on the calling thread (ordered_results, which takes check), so
    unit must be safe to run on threads and read to call on them. warm, when files run at once,
    is called on the calling thread before any starts, to compile what unit's compiled code
    would otherwise compile on a worker (clustering._compile_kernels). planned, when given, hears
    (files read, files at once, each one's n_jobs) on the calling thread before warm and before
    any file starts, for a caller to say how the pass runs. settings.row_filters, on
    the raw events, AND with the populations chosen. A file whose populations alone keep too few
    cells isn't read, and comes with None from unit; a file keeping fewer than MIN_KEPT_EVENTS
    once filtered is for unit and the caller to leave out. The cofactor must be a number, or a
    tuple of one per channel: "auto" is refused, as cluster_stage resolves it before this runs. A
    channel holding NaN or an infinite value is refused unless refuse is off, for finite_channels
    to find."""
    filters = settings.filters()
    keeps = [pick_events(s["masks"], pops) for s, pops in zip(samples, chosen)]
    if not any(keep.sum() >= MIN_KEPT_EVENTS for keep in keeps):
        raise FlowError("no file has cells kept, so there is nothing to cluster")
    for s, keep in zip(samples, keeps):
        missing = [f.column for f in filters if f.column not in s["pnn"]]
        if keep.any() and missing:
            raise FlowError(
                f"{{param}} names {missing[0]}, which {s['path'].name} doesn't have; its "
                f"channels: {', '.join(s['pnn'])}",
                "row_filters",
            )
    if isinstance(settings.cofactor, str):
        raise FlowError(
            "{param} is auto, which cluster_stage resolves from the cells it clusters; give this "
            "step the cofactors resolve_cofactor picks",
            "cofactor",
        )
    least = 1 if filters else MIN_KEPT_EVENTS  # filters can only take cells away
    kept = [np.flatnonzero(keep) for keep in keeps]
    read_ = [i for i, rows in enumerate(kept) if len(rows) >= least]
    peaks = [_peak(samples[i], len(kept[i]), len(channels), settings, nuggets) for i in read_]
    workers, inner = file_workers(
        settings.n_jobs,
        len(read_),
        lambda n_jobs: max(p(n_jobs) for p in peaks),
        share=memory_share,
    )

    def job(i: int, stop: Callable[[], bool]):
        s = samples[i]
        x, rows = _kept_cells(s, kept[i], channels, settings.cofactor, read, filters)
        if refuse:
            _refuse_non_finite(s["path"].name, channels, x)
        if stop():
            raise Abandoned
        return rows, unit(i, x, rows, inner)

    jobs = [partial(job, i) if len(rows) >= least else None for i, rows in enumerate(kept)]
    if planned is not None:
        planned(len(read_), workers, inner)
    if warm is not None and workers > 1:
        warm()
    with closing(ordered_results(jobs, workers, check=check)) as results:
        for i, (s, rows, got) in enumerate(zip(samples, kept, results)):
            yield (i, s, rows, None) if got is None else (i, s, *got)
