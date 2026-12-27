"""datanuggets_flow: reading an FCS file, the gate and cluster settings, and the stages of a gate
job and a flow run with the run folder's record keeping around them."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path


def read_fcs(path: Path):
    """(events, pnn, pns) for one FCS file."""
    from datanuggets_flow.pipeline import read_fcs as read

    return read(path)


def read_ranges(path: Path) -> list[float | None]:
    """Each channel's range from the file's $PnR, in channel order, decoded as the package's
    read_ranges decodes it; None for a channel whose header gives no usable range."""
    from datanuggets_flow.pipeline import read_ranges as read

    return list(read(path)[1])


def default_channels(pnn: Sequence[str], pns: Sequence[str], name: str) -> list[str]:
    """The package's own rule (resolve_channels with default settings) for one file; [] when the
    file has no channel it would pick."""
    from datanuggets_flow.exceptions import FlowError
    from datanuggets_flow.pipeline import resolve_channels
    from datanuggets_flow.settings import ClusterSettings

    sample = {"pnn": list(pnn), "pns": list(pns), "path": Path(name)}
    try:
        channels, _ = resolve_channels([sample], ClusterSettings())
    except FlowError:
        return []
    return channels


def colour_channels(pnn: Sequence[str]) -> list[str]:
    """A file's colour channels, sorted and each once: the $PnN names the package's default rule
    (pipeline.default_channels) clusters. Files whose lists are equal are one dataset."""
    from datanuggets_flow.pipeline import default_channels

    return sorted(set(default_channels(pnn)))


# ---- settings -----------------------------------------------------------------------------


def gate_defaults() -> dict:
    from datanuggets_flow.settings import GateSettings

    return GateSettings().to_dict()


def gate_settings(data: Mapping, n_files: int, pnn: Sequence[str] = ()):
    """GateSettings.from_dict(data).check(n_files), with fsc and ssc that aren't set taken from
    the first file's channels pnn by the package's rule (on_channels), so the record names the
    channels the gate takes."""
    from datanuggets_flow.pipeline import on_channels
    from datanuggets_flow.settings import GateSettings

    settings = GateSettings.from_dict(dict(data)).check(n_files)
    return on_channels(settings, pnn) if pnn else settings


def cluster_defaults() -> dict:
    from datanuggets_flow.settings import ClusterSettings

    out = ClusterSettings().to_dict()
    out.pop("n_jobs", None)
    return out


def cluster_settings(data: Mapping):
    """ClusterSettings.from_dict(data).check()."""
    from datanuggets_flow.settings import ClusterSettings

    return ClusterSettings.from_dict(dict(data)).check()


def cofactor_rule() -> dict:
    """How the auto cofactor picks: per channel, from the cells the run clusters, the SD of its
    cells below 0 where at least min_negative_fraction of them are below 0, never under floor,
    and floor otherwise. It needs the cells, so a client can't preview the numbers."""
    from datanuggets_flow._defaults import FLOW_COFACTOR_FLOOR, FLOW_COFACTOR_MIN_NEGATIVE

    return {
        "rule": "per_channel",
        "floor": float(FLOW_COFACTOR_FLOOR),
        "min_negative_fraction": float(FLOW_COFACTOR_MIN_NEGATIVE),
    }


def run_transform(record: Mapping) -> dict:
    """A run.json's Transform stage as the package reads it: a per-channel auto record, or one
    of the earlier header rule with its range, as written; an older arcsinh with no
    cofactor_from is read as set, and a record without the stage gets it from its settings."""
    from datanuggets_flow import state

    return state.run_transform(dict(record))


# ---- stages (worker only) -----------------------------------------------------------------


def gate_stage(
    paths: Sequence[Path],
    out: Path,
    settings,
    *,
    on_event: Callable,
    n_jobs: int = -1,
    check: Callable[[], None] | None = None,
    jobs_at_once: int = 1,
) -> None:
    """The package's gate stage, reading and gating up to n_jobs files at once (-1 for one per
    core), so check, the job's cancel check, is also asked before each file starts and, with files
    at once, while it waits for one, not only at each event. As cluster_stage's passes, the files
    at once of each of the jobs_at_once jobs the server runs at once hold at most the package's
    FLOW_MEMORY_SHARE over that many of the memory free, and the outputs are the same bits."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE
    from datanuggets_flow.pipeline import gate_stage as stage

    share = FLOW_MEMORY_SHARE / max(1, jobs_at_once)
    stage(
        list(paths),
        out,
        settings,
        on_event=on_event,
        n_jobs=n_jobs,
        check=check,
        memory_share=share,
    )


def load_gates(folder: Path):
    """The gate folder's record and samples, as datanuggets_flow.state reads them."""
    from datanuggets_flow import state

    return state.load_gates(folder)


def start_run(out: Path) -> None:
    """Refuses a folder that already holds a run, then marks out as a run in progress."""
    from datanuggets_flow import state

    state.check_new(out)
    state.begin(out)


def cluster_stage(
    samples,
    chosen: list[list[int]],
    out: Path,
    settings,
    *,
    on_event: Callable,
    check: Callable[[], None] | None = None,
    jobs_at_once: int = 1,
):
    """The package's cluster stage. Its passes over the files read several at once (settings'
    n_jobs shared between them), so check, the job's cancel check, is also asked before each
    file a pass reads and, with files at once, while it waits for one, not only at each
    event. The server runs up to jobs_at_once jobs at once (its workers), so the files at once
    of each hold at most the package's FLOW_MEMORY_SHARE over that many of the memory free:
    together they stay within the share one run has, and the outputs are the same bits."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE
    from datanuggets_flow.pipeline import cluster_stage as stage

    share = FLOW_MEMORY_SHARE / max(1, jobs_at_once)
    return stage(samples, chosen, out, settings, on_event=on_event, check=check, memory_share=share)


def write_run(
    out: Path,
    gates: Path,
    settings,
    chosen,
    channels,
    labels,
    *,
    scaling=None,
    cofactor=None,
    pool=None,
) -> None:
    """run.json, with the Transform stage (cofactor, the run's RunResult.cofactor: each
    channel's cofactor auto picked, or the number set), the Scale stage's pooled mean and SD
    (scaling, the run's pool.scaling; None when the stage was off) and, given the run's pool,
    the clustering block the package's clustering_record writes: the method, k asked and k
    used, the nuggets clustered and dropped (weight 0), the cells clustered, the total WWCSS,
    and the create.DN and clustering calls that rebuild the run in R."""
    from datanuggets_flow import state

    state.write_run(
        out,
        gates,
        settings,
        chosen,
        channels,
        labels,
        scaling=scaling,
        cofactor=cofactor,
        pool=pool,
    )


def finish_run(out: Path) -> None:
    from datanuggets_flow import state

    state.finish(out)


# ---- a run's files, read back (features/cellrows) ----------------------------------------

GATE_ENTRY_KEYS = ("number", "name", "size", "sha256", "n_events", "pnn", "pns")


def gate_entries(folder: Path) -> list[dict]:
    """gates.json's files, in gate order, as dicts of number, name, size, sha256, n_events, pnn
    and pns (keys of datanuggets_flow.state.ENTRY_KEYS, less the path and the gating numbers).
    Raises OSError or ValueError when gates.json can't be read or lacks one of them."""
    import json

    from datanuggets_flow.state import ENTRY_KEYS

    keys = [k for k in ENTRY_KEYS if k in GATE_ENTRY_KEYS]
    record = json.loads((folder / "gates.json").read_text(encoding="utf-8"))
    try:
        return [{k: f[k] for k in keys} for f in record["files"]]
    except (KeyError, TypeError) as e:
        raise ValueError(f"gates.json has no {e}") from None


def file_check(path: Path, size: int, sha256: str) -> str:
    """'match', 'missing', 'size' or 'sha256': the package's own check that a recorded file is
    the one it read (state.check_identity, what load_gates asks of every gated file), as a word,
    so the caller can name the file by its upload rather than by its path."""
    from datanuggets_flow.exceptions import FlowError
    from datanuggets_flow.state import check_identity

    if not path.is_file():
        return "missing"
    if path.stat().st_size != size:
        return "size"
    try:
        check_identity({"path": path, "number": 0, "size": size, "sha256": sha256})
    except FlowError:
        return "sha256"
    return "match"


def fcs_header(path: Path) -> dict:
    """What a file's TEXT segment says about the values flowio's preprocess gives (no event is
    read): its $FIL, whether it has a spillover matrix, for each channel in order a note where
    preprocess changes the value the DATA segment holds (a $PnE log scale decoded, a $PnG gain
    divided out, a Time channel times $TIMESTEP), or None where it changes nothing. Also its
    $DATATYPE ("datatype"), and the Time channel whose value is its stored value times $TIMESTEP:
    its index ("time") and $TIMESTEP as written ("timestep"), both None when preprocess scales
    no Time channel or decodes it from a log scale after scaling it."""
    import flowio

    fd = flowio.FlowData(str(path), only_text=True)
    text = {str(k).lower().lstrip("$"): str(v).strip() for k, v in fd.text.items()}
    step = text.get("timestep", "")
    scaled = fd.time_index is not None and bool(step) and float(step) != 1.0
    notes: list[str | None] = []
    time = None
    for k in sorted(fd.channels):  # flowio's own parse, in the order as_array does it
        said = []
        log = fd.channels[k]["pne"][0] > 0
        if k - 1 == fd.time_index and scaled:
            said.append(f"times $TIMESTEP {step}")
            time = None if log else fd.time_index
        if log:
            said.append(f"$P{k}E {text.get(f'p{k}e')}: stored on a log scale, decoded to linear")
        if fd.channels[k]["png"] not in (0, 1.0):
            said.append(f"divided by $P{k}G {text.get(f'p{k}g')}")
        notes.append("; ".join(said) or None)
    spill = text.get("spillover") or text.get("spill") or ""
    return {"fil": text.get("fil") or None, "spillover": bool(spill), "notes": notes,
            "datatype": text.get("datatype", "").upper(), "time": time,
            "timestep": None if time is None else step}  # fmt: skip


def center_method(settings: Mapping) -> str:
    """The center method a run's settings say its nuggets took, as the package loads them: a
    record from before the method was recorded loads as "mean"."""
    from datanuggets_flow.settings import ClusterSettings

    try:
        return str(ClusterSettings.from_dict(dict(settings)).center_method)
    except Exception:  # noqa: BLE001  a record the package can't load: say what it names
        return str(settings.get("center_method") or "mean")


def read_memory(
    n_events: int, n_channels: int, rows: int, readers: int = 1
) -> tuple[int, int | None]:
    """(bytes, budget): the memory reading one file holds at its peak, as the package estimates a
    run's read (FLOW_READ_PEAK times its float64 events, and the rows taken from them), and this
    read's part of the memory free now: the package's FLOW_MEMORY_SHARE over readers, the reads
    and jobs that may plan on that memory at once (None where the free memory can't be read)."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE, FLOW_READ_PEAK
    from datanuggets_flow._pipeline.perfile import memory_budget

    need = FLOW_READ_PEAK * n_events * n_channels * 8 + 3 * rows * n_channels * 8
    return int(need), memory_budget(FLOW_MEMORY_SHARE / max(1, readers))
