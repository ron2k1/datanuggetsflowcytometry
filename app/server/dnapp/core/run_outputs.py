"""Reading a finished run's folder, the format the package writes and more than one feature reads:
the files it offers, its clusters, a flow run's files and groups, and its nuggets and Transform
stage (the plot payload's, which a report reads too). Nothing here computes what the package
computes."""

from __future__ import annotations

from pathlib import Path

from dnapp.core.errors import ApiError
from dnapp.core.package import flow
from dnapp.core.payload import q, read_csv

KINDS = {".csv": "csv", ".png": "png", ".json": "json", ".txt": "txt"}
SKIP_FILES = ("INCOMPLETE.txt",)
# columns of groups.csv, group_summary.csv and group_markers.csv that hold names the user or the
# files chose, read as the text written (read_csv's text)
GROUP_TEXT = ("group", "file", "label")


# ---- files --------------------------------------------------------------------------------


def run_files(out: Path) -> dict[str, str]:
    """name -> path relative to out for every file a finished run offers: its own files, then
    plots/*.png under their own names (prefixed plots- when that name is taken)."""
    files: dict[str, str] = {}
    if not out.is_dir():
        return files
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name not in SKIP_FILES and p.suffix.lower() in KINDS:
            files[p.name] = p.name
    plots = out / "plots"
    if plots.is_dir():
        for p in sorted(plots.iterdir()):
            if p.is_file() and p.suffix.lower() in KINDS:
                name = p.name if p.name not in files else f"plots-{p.name}"
                files[name] = f"plots/{p.name}"
    return files


def file_entries(out: Path) -> list[dict]:
    return [
        {"name": name, "bytes": (out / rel).stat().st_size, "kind": KINDS[Path(rel).suffix.lower()]}
        for name, rel in run_files(out).items()
    ]


# ---- clusters -----------------------------------------------------------------------------


def clusters(out: Path) -> list[dict]:
    """The run's clusters from its cluster_colors.csv, which numbers clusters and parents from 1."""
    df = read_csv(out / "cluster_colors.csv")
    return [
        {"cluster": int(c), "parent": int(p), "color": str(col)}
        for c, p, col in zip(df["cluster"], df["parent"], df["color"])
    ]


# ---- a flow run's files and groups --------------------------------------------------------


def flow_groups(out: Path, settings: dict) -> dict[int, str]:
    """file_number -> group, from groups.csv, or from the settings when it is missing."""
    path = out / "groups.csv"
    if path.is_file():
        g = read_csv(path, text=GROUP_TEXT)
        return {int(n): str(v) for n, v in zip(g["file_number"], g["group"])}
    groups = settings.get("groups")
    return {i + 1: str(v) for i, v in enumerate(groups)} if groups else {}


def kept_files(out: Path) -> list[tuple[int, str]]:
    s = read_csv(out / "cluster_summary.csv")
    seen = {}
    for n, name in zip(s["file_number"], s["file"]):
        seen.setdefault(int(n), str(name))
    return sorted(seen.items())


def group_order(groups: dict[int, str], kept: list[int]) -> list[str] | None:
    if not groups:
        return None
    order: list[str] = []
    for n in kept:
        g = groups.get(n)
        if g is not None and g not in order:
            order.append(g)
    return order


# ---- a flow run's nuggets and Transform stage, as the plot payload and a report read them ---


def flow_nuggets(out: Path):
    import pandas as pd

    parts = []
    for f in sorted(out.glob("nuggets_*.csv"), key=lambda p: int(p.stem.split("_")[1])):
        df = read_csv(f)
        df.insert(0, "file_number", int(f.stem.split("_")[1]))
        parts.append(df)
    if not parts:
        raise ApiError("wrong_state", "This run has no nugget tables.")
    nug = pd.concat(parts, ignore_index=True)
    return nug[nug["weight"].to_numpy(dtype=float) > 0].reset_index(drop=True)


def flow_transform(record: dict) -> list[dict]:
    """A flow plot's transform list: the Transform stage as run.json records it, unrounded, then
    the Scale stage as {"name": "scale", "mean", "sd"} when run.json records one. The Transform
    stage is arcsinh with cofactor_from "auto" and cofactors, one per channel in the order of
    columns, with negative_fraction, negative_sd, floor and min_negative_fraction; or arcsinh
    with the one cofactor set; or, for a run.json of the earlier header rule, arcsinh with its
    one auto cofactor and the range it was picked by. none adds nothing; a run.json from before
    cofactor_from reads as set, and one from before the stage was recorded takes its settings'
    cofactor. The centers are in the Transform stage's units either way, since the CSVs undo the
    Scale stage, so "scale" says what the nuggets were clustered on, not how to read them."""
    t = flow.run_transform(record)
    steps = [t] if t.get("name") == "arcsinh" else []
    st = record.get("standardize")
    if isinstance(st, dict):
        steps.append({"name": "scale", "mean": q(st["mean"]), "sd": q(st["sd"])})
    return steps
