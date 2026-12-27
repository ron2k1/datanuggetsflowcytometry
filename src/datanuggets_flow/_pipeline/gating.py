"""The gate step: each file read and gated with Cabrera's finder, and its populations
counted and described, a line each, several files at once as the clustering passes read theirs
(_pipeline.perfile)."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from concurrent.futures import Future, wait
from contextlib import closing
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from datanuggets_flow._defaults import (
    FLOW_CHANNEL_SUFFIX,
    FLOW_GATE_WORK_BYTES,
    FLOW_MEMORY_SHARE,
    FLOW_N_JOBS,
    FLOW_OFFSCALE_MAX,
    FLOW_READ_PEAK,
    FLOW_WAIT_S,
)
from datanuggets_flow._pipeline.clustering import SCATTER, default_channels
from datanuggets_flow._pipeline.fcs import _shape, read_fcs, read_ranges
from datanuggets_flow._pipeline.perfile import Abandoned, file_workers, ordered_results
from datanuggets_flow._pipeline.records import (
    OnEvent,
    PopStats,
    RangesReader,
    Reader,
    Sample,
    StageEvent,
)
from datanuggets_flow._validate import check_n_jobs
from datanuggets_flow.exceptions import FlowError
from datanuggets_flow.gate import gate_peaks

if TYPE_CHECKING:
    from datanuggets_flow.settings import GateSettings


def gate_channels(
    pnn: Sequence[str], fsc: str | None = None, ssc: str | None = None
) -> tuple[str | None, str | None]:
    """The gate's two channels for a file with channels pnn, fsc and ssc where given. One not
    given is the file's forward scatter for fsc, side scatter for ssc: its first channel named
    so (SCATTER) ending in -A, else its first named so, else the first of its default_channels,
    as on a mass cytometer, which records no scatter. Never the other's channel; None when the
    file has no channel left."""
    forward, side = SCATTER

    def pick(scatter: re.Pattern[str], other: str | None) -> str | None:
        named = [c for c in pnn if scatter.match(c) and c != other]
        areas = [c for c in named if c.endswith(FLOW_CHANNEL_SUFFIX)]
        rest = [c for c in default_channels(pnn) if c != other]
        return next(iter(areas + named + rest), None)

    fsc = fsc or pick(forward, ssc)
    return fsc, ssc or pick(side, fsc)


def on_channels(settings: GateSettings, pnn: Sequence[str]) -> GateSettings:
    """settings with fsc and ssc that aren't set taken from channels pnn by gate_channels. The
    gate step settles them on its first file; a caller that draws or records its samples settles
    them the same way, on the first sample's channels."""
    fsc, ssc = gate_channels(pnn, settings.fsc, settings.ssc)
    return replace(settings, fsc=fsc, ssc=ssc)


def gate_notes(stats: Sequence[PopStats], kept: int, disc: str) -> list[str]:
    """A line under a file's populations when one is empty under the reference area rule, which
    can draw a peak's area where there are no events, or when no peak was kept."""
    if not kept:
        return [
            (
                "  No peak was kept, so this file has no populations: a few events far beyond the "
                "rest can squeeze the others into the grid's edge, where no peak is kept"
            )
        ]
    empty = [f"Pop {p.pop}" for p in stats if not p.events]
    if empty and disc == "reference":
        return [
            (
                f"  {', '.join(empty)} {'holds' if len(empty) == 1 else 'hold'} no events: the "
                "reference area rule draws each area about the peak mirrored across the diagonal, "
                "the peak-centred rule (disc peak) about the peak"
            )
        ]
    return []


def on_scale(scatter, channels, ranges) -> np.ndarray | None:
    """The events inside each gate channel's range ($PnR; ranges is read_ranges' channels and one
    range or None for each), or None to gate every event: when none is past it, or when more than
    FLOW_OFFSCALE_MAX of them are, since then the range doesn't describe the values."""
    inside = np.ones(len(scatter[0]), dtype=bool)
    names, tops = ranges
    for values, channel in zip(scatter, channels):
        # the first channel of the name, as the gate reads (pnn.index)
        top = tops[names.index(channel)] if channel in names else None
        if top is not None:
            inside &= values <= top
    past = len(inside) - int(inside.sum())
    return inside if 0 < past <= FLOW_OFFSCALE_MAX * len(inside) else None


def population_stats(fsc, ssc, masks, peaks) -> list[PopStats]:
    """Each population's PopStats, from the file's scatter channels, its masks and the grid cell
    each population grows from (FinderPeaks.peaks, one row per mask column)."""
    return [
        PopStats(
            j + 1,
            int(m.sum()),
            100 * float(m.mean()),
            float(np.median(fsc[m])) if m.any() else 0.0,
            float(np.median(ssc[m])) if m.any() else 0.0,
            (int(peaks[j][0]), int(peaks[j][1])),
        )
        for j, m in enumerate(np.asarray(masks, dtype=bool).T)
    ]


def population_table(stats: Sequence[PopStats], fsc_name: str, ssc_name: str) -> list[str]:
    """The line the CLI prints for each population, with its scatter channels' names."""
    return [
        f"  Pop {p.pop}: {p.events:>9,} events ({p.percent:4.1f}%), median {fsc_name} "
        f"{p.median_fsc:>9,.0f}, {ssc_name} {p.median_ssc:>9,.0f}"
        for p in stats
    ]


def _gate_one(
    i: int,
    path: Path,
    events: np.ndarray,
    pnn: Sequence[str],
    pns: Sequence[str],
    settings: GateSettings,
    ranges: RangesReader | None,
    n: int,
) -> tuple[Sample, StageEvent]:
    """File i, read from path as events with channels pnn and pns, gated on settings.fsc against
    settings.ssc, its populations counted, of n files: its Sample, and its "gate" event."""
    scatter = []
    for param, channel in (("fsc", settings.fsc), ("ssc", settings.ssc)):
        if channel not in pnn:
            lacks = f"no channel {channel}" if channel else "no channel left to gate on"
            raise FlowError(
                f"{path.name} has {lacks}; its channels: {', '.join(pnn)}; set {{param}} to one",
                param,
            )
        # a copy, so the events can be freed while gates.png waits for it
        scatter.append(events[:, pnn.index(channel)].copy())
        if not np.isfinite(scatter[-1]).all():
            raise FlowError(
                f"{path.name}'s {channel} holds values that aren't numbers (NaN or infinite); "
                "set {param} to another channel",
                param,
            )
    fsc, ssc = scatter
    finder = settings.for_file(i)
    channels = (settings.fsc, settings.ssc)
    inside = on_scale(scatter, channels, ranges(path)) if ranges else None
    if inside is None:
        masks, peaks = gate_peaks(fsc, ssc, **finder)
    else:
        found, peaks = gate_peaks(fsc[inside], ssc[inside], **finder)
        masks = np.zeros((len(fsc), found.shape[1]), dtype=bool)
        masks[inside] = found
    stats = population_stats(fsc, ssc, masks, peaks.peaks)
    table = population_table(stats, settings.fsc, settings.ssc)
    sample = Sample(
        number=i + 1,
        path=path,
        n_events=len(fsc),
        pnn=pnn,
        pns=pns,
        masks=masks,
        peaks=peaks,
        stats=stats,
        table=table,
        local_maxima=len(peaks.candidates),
        t11=finder["t11"],
        t21=finder["t21"],
        fsc=fsc,
        ssc=ssc,
    )
    lines = [
        f"\nFile {i + 1}, {path.name}: {len(fsc):,} events",
        "\n".join(table),
        f"  {len(peaks.candidates)} local maxima, {len(peaks.peaks)} kept as peaks",
        *gate_notes(stats, len(peaks.peaks), settings.disc),
    ]
    if inside is not None:
        lines.append(
            f"  {len(fsc) - int(inside.sum()):,} events past the range of {channels[0]} "
            f"or {channels[1]} are left out of every population"
        )
    data = {"events": len(fsc), "local_maxima": len(peaks.candidates), "populations": stats}
    return sample, StageEvent("gate", i + 1, n, "\n".join(lines), data)


def _settled(channels: Future, stop: Callable[[], bool]) -> GateSettings:
    """The settings with the channels file 1's job settles on, for a later file's job, waited for
    FLOW_WAIT_S at a time so that a stop ends the wait. Abandoned when the run no longer needs the
    file, or when file 1 failed, whose own error then stops the run."""
    while not channels.done():
        if stop():
            raise Abandoned
        wait([channels], timeout=FLOW_WAIT_S)
    if stop() or channels.exception() is not None:
        raise Abandoned
    return channels.result()


def gate_files(
    paths: Sequence[Path],
    settings: GateSettings,
    *,
    read: Reader = read_fcs,
    ranges: RangesReader | None = None,
    on_event: OnEvent | None = None,
    n_jobs: int = FLOW_N_JOBS,
    check: Callable[[], None] | None = None,
    memory_share: float = FLOW_MEMORY_SHARE,
) -> list[Sample]:
    """Each file read and gated on settings.fsc against settings.ssc with Cabrera's finder, its
    populations counted, in the order given. fsc and ssc not set are settled on the first file's
    channels (on_channels), and the files after it are gated on those. The first event is "gate"
    with file None, an empty message and {"files": n, "at_once": w}, the files and how many are
    read and gated at once, sent before any file is read; then a "gate" event per file carries
    its lines. memory_share, the settings, against the number of files, and n_jobs are checked
    before any file is read, since a backend calls this without the CLI's checks, and a file
    without either channel, or with NaN or an infinite value in one, stops the run before it is
    gated.
    ranges gives each file's channel ranges for on_scale; it defaults to read_ranges when read is
    read_fcs, and to none for a stand-in reader with no file behind it.

    Up to n_jobs files (-1 for one per core) are read and gated at once on threads, as the
    clustering passes read theirs (perfile.ordered_results), as many as fit in memory_share of
    the memory free by each file's read and FLOW_GATE_WORK_BYTES per event, from its $TOT and
    $PAR, read from its TEXT segment; n_jobs and the cores alone set them when no file's can be
    read so, as for a stand-in reader's paths. read and ranges are called from several threads
    at once and must be safe to; read_fcs and read_ranges are. A later file's job, once its file
    is read, waits for file 1's to settle the channels. The samples, the events and the warnings
    come on the calling thread in file order, so every output is the same whatever n_jobs but
    for the first event's "at_once", and for a warning the filters show once per place in the
    code, as Python's default filters do: that one is shown at the turn of the file that raised
    it first, as in the clustering passes ("always" for its category shows each file's at its
    turn). The lowest-numbered file that fails stops the run with its
    own error, file 1's included, once the files before it are done; check, a backend's cancel
    check that raises to stop the run, is asked before each file starts and, while files run at
    once, every FLOW_WAIT_S while the calling thread waits. No thread is left behind."""
    if not 0 < memory_share <= 1:  # NaN fails too
        raise ValueError(f"memory_share is {memory_share}; give a share above 0 and up to 1")
    if not paths:
        raise FlowError("no files to gate")
    settings.check(len(paths))
    try:
        check_n_jobs(n_jobs)
    except ValueError:
        raise FlowError(
            f"{{param}} is {n_jobs}; it takes -1 (every core) or 1 or more", "n_jobs"
        ) from None
    if ranges is None and read is read_fcs:
        ranges = read_ranges
    paths, n = [Path(p) for p in paths], len(paths)
    # $TOT and $PAR, read only when files could run at once
    shapes = [_shape(p) for p in paths] if n > 1 and n_jobs != 1 else []
    known = [s for s in shapes if s is not None]

    def cost(_inner: int) -> float:
        return max(FLOW_READ_PEAK * 8 * e * p + FLOW_GATE_WORK_BYTES * e for e, p in known)

    workers, _ = file_workers(n_jobs, n, cost if known else None, share=memory_share)
    if on_event:
        on_event(StageEvent("gate", None, n, "", {"files": n, "at_once": workers}))
    settled: Future = Future()  # file 1's settings, with the channels it settles on

    def job(i: int, stop: Callable[[], bool]) -> tuple[Sample, StageEvent]:
        if i == 0:
            try:
                events, pnn, pns = read(paths[0])
                gated = on_channels(settings, pnn)
            except BaseException as e:
                settled.set_exception(e)  # the files waiting for it are abandoned
                raise
            settled.set_result(gated)
        else:
            events, pnn, pns = read(paths[i])
            gated = _settled(settled, stop)
        return _gate_one(i, paths[i], events, pnn, pns, gated, ranges, n)

    samples = []
    jobs = [partial(job, i) for i in range(n)]
    with closing(ordered_results(jobs, workers, check=check)) as results:
        for sample, event in results:
            samples.append(sample)
            if on_event:
                on_event(event)
    return samples
