"""Cells tables (docs/app/cell-rows.md, contract section 3.9) on real flow events: 202's recorded
events uploaded twice, gated, and clustered twice (center method original, then mean). Each table
is checked against the run's own outputs: its rows against events_N.csv, its arcsinh values bit
for bit against cells.csv, its FCS values against flowio's read of the upload, its distances
recomputed here from run.json and nuggets_N.csv, its CSV line by line, and every refusal naming
the file by its upload, with no server path. The test that deletes the gate and an upload runs
last in this module."""

from __future__ import annotations

import copy
import io
import json
import threading
import time
import zipfile
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from testkit import API, assert_error, assert_no_paths, upload, wait_job

SMALL = {"dn_num1": 1500, "dn_num2": 150, "k": 12, "tsne": True}
RUN = {"gate_id": "g1", "pops": [[1], [1, 2]], "cells_per_file": 300, **SMALL}
NAMES = {1: ("202.fcs", "u1"), 2: ("202-2.fcs", "u2")}
SCALED = (
    "Distance to the nugget's center, where each cell was assigned to its nugget: arcsinh(x / c) "
    "of the clustered channels, each scaled to SD 1 over the run's kept cells; Euclidean, in "
    "those SD units."
)
ORIGINAL = (
    " The center is one of the nugget's cells, the one each cell was assigned by (center method "
    "original), tagged center."
)
MEAN = (
    " The center is the mean of the nugget's cells (center method mean), so no cell is tagged; "
    "the cells were assigned to a first-pass center this run did not keep."
)


@pytest.fixture(scope="module")
def cells(tmp_path_factory, fcs_202):
    from fastapi.testclient import TestClient

    from dnapp.main import create_app
    from testkit import make_settings

    settings = make_settings(tmp_path_factory.mktemp("cellrows"), "local")
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    client.__enter__()
    for _ in range(2):
        assert upload(client, fcs_202).status_code == 201
    r = client.post(f"{API}/flow/gates", json={"uploads": ["u1", "u2"], "settings": {}})
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    for extra in ({}, {"center_method": "mean", "tsne": False}):
        r = client.post(f"{API}/flow/runs", json={**RUN, **extra})
        assert r.status_code == 202, r.text
        job = wait_job(client, r.json()["job"]["id"])
        assert job["status"] == "done", job
    yield client, settings
    client.__exit__(None, None, None)


@pytest.fixture
def caps(cells, monkeypatch):
    """caps(**over): the running server's caps with over, for this test only."""
    state = cells[0].app.state.dn

    def set_caps(**over):
        caps = replace(state.settings.caps, **over)
        monkeypatch.setattr(state, "settings", replace(state.settings, caps=caps))

    return set_caps


# ---- helpers ----------------------------------------------------------------------------------


def out(settings, rid: str = "r1"):
    return settings.data_dir / "ws" / "local" / "runs" / rid


def events(settings, n: int, rid: str = "r1") -> pd.DataFrame:
    return pd.read_csv(out(settings, rid) / f"events_{n}.csv")


def nuggets(settings, n: int, rid: str = "r1") -> pd.DataFrame:
    return pd.read_csv(out(settings, rid) / f"nuggets_{n}.csv")


def run_json(settings, rid: str = "r1") -> dict:
    return json.loads((out(settings, rid) / "run.json").read_text(encoding="utf-8"))


def service(client):
    return client.app.state.dn.features["cellrows"]


def upload_path(client, uid: str):
    state = client.app.state.dn
    ws = state.workspaces.local()
    return state.uploads.path(ws, state.uploads.find(ws, uid))


def get(client, path: str, rid: str = "r1", **q) -> dict:
    r = client.get(f"{API}/runs/{rid}/{path}", params=q)
    assert r.status_code == 200, r.text
    return r.json()


PAGES: dict = {}


def whole(client, path: str, rid: str = "r1", **q) -> tuple[dict, dict]:
    """A table's first page (limit 1000) and every row of it, page by page, as one column dict."""
    key = (rid, path, tuple(sorted(q.items())))
    if key not in PAGES:
        first = get(client, path, rid, limit=1000, **q)
        rows = {k: (None if v is None else list(v)) for k, v in first["rows"].items()}
        for offset in range(1000, first["matched"], 1000):
            page = get(client, path, rid, limit=1000, offset=offset, **q)
            assert page["offset"] == offset
            for k, v in page["rows"].items():
                if v is not None:
                    rows[k] += v
        assert len(rows["event0"]) == first["matched"]
        PAGES[key] = (first, rows)
    return PAGES[key]


def cluster_counts(settings, rid: str = "r1") -> dict[int, dict[int, int]]:
    """cluster -> {file number: cells}, from events_N.csv."""
    counts: dict[int, dict[int, int]] = {}
    for n in (1, 2):
        for c, k in events(settings, n, rid).cluster.value_counts().items():
            counts.setdefault(int(c), {})[n] = int(k)
    return counts


def both(settings) -> tuple[int, dict[int, int]]:
    """The largest cluster with cells in both files, and its cells by file."""
    counts = cluster_counts(settings)
    c = max((c for c, k in counts.items() if len(k) == 2), key=lambda c: sum(counts[c].values()))
    return c, counts[c]


class Counter:
    """livecells.rows_values, counting its calls, and slowed or failing on asked calls."""

    def __init__(self, monkeypatch, sleep: float = 0.0, fail_at: int | None = None):
        from dnapp.core.errors import ApiError
        from dnapp.core.package import livecells

        self.calls = 0
        real = livecells.rows_values

        def counted(*a, **k):
            self.calls += 1
            if self.calls == fail_at:
                raise ApiError("wrong_state", "202-2.fcs went away mid-read")
            time.sleep(sleep)
            return real(*a, **k)

        monkeypatch.setattr(livecells, "rows_values", counted)


# ---- the run's record of its files ------------------------------------------------------------


def test_a_new_run_writes_sources_json(cells):
    client, settings = cells
    text = (out(settings) / "sources.json").read_text(encoding="utf-8")
    rec = json.loads(text)
    assert set(rec) == {"schema", "gate", "files"}
    assert (rec["schema"], rec["gate"]) == ("dnapp-run-sources/1", "g1")
    gates_json = settings.data_dir / "ws" / "local" / "gates" / "g1" / "gates.json"
    gates = json.loads(gates_json.read_text(encoding="utf-8"))
    assert len(rec["files"]) == len(gates["files"]) == 2
    for f, e, uid in zip(rec["files"], gates["files"], ("u1", "u2"), strict=True):
        assert f["upload"] == uid
        for k in ("number", "name", "size", "sha256", "n_events", "pnn", "pns"):
            assert f[k] == e[k], k
    assert [f["name"] for f in rec["files"]] == ["202.fcs", "202-2.fcs"]
    assert_no_paths(text, settings.data_dir)
    manifest = {f["name"] for f in client.get(f"{API}/runs/r1").json()["files"]}
    assert "sources.json" in manifest
    z = zipfile.ZipFile(io.BytesIO(client.get(f"{API}/runs/r1/download.zip").content))
    assert "sources.json" in z.namelist()


def test_the_plot_gives_each_files_event_count(cells, monkeypatch):
    """The point card's "of N events" (R2.1) reads it, from sources.json alone: the gate's
    gates.json is read only for a run made before runs wrote one."""
    from dnapp.core.package import flow

    client, _ = cells
    read = []
    real = flow.gate_entries
    monkeypatch.setattr(flow, "gate_entries", lambda folder: read.append(folder) or real(folder))
    plot = client.get(f"{API}/runs/r1/plot").json()
    assert [(f["number"], f["events"]) for f in plot["files"]] == [(1, 50_000), (2, 50_000)]
    assert read == []


# ---- rows ---------------------------------------------------------------------------------------


def test_a_nuggets_cells_are_its_rows_of_events_csv(cells):
    client, settings = cells
    ev, nug = events(settings, 1), nuggets(settings, 1)
    assert (nug.nugget0 == nug.index).all()
    held = nug.index[nug.weight > 0].tolist()
    rng = np.random.default_rng(12)
    picks = {held[0], int(nug.weight.idxmax()), *rng.choice(held, 20, replace=False).tolist()}
    for n0 in sorted(picks):
        first, rows = whole(client, f"nuggets/1/{n0}/cells", sort="event")
        want = ev.event0[ev.nugget0 == n0].tolist()
        assert rows["event0"] == want
        assert first["total"] == first["matched"] == len(want) == nug.weight[n0]
        assert set(rows["file"]) == {1} and set(rows["nugget0"]) == {n0}
        c = int(nug.cluster[n0])
        assert set(rows["cluster"]) == {c}
        assert first["scope"] == {"kind": "nugget", "file": 1, "nugget0": n0, "nugget": n0 + 1,
                                  "cluster": c}  # fmt: skip
        f = first["files"][0]
        assert (f["number"], f["name"], f["upload"], f["n_events"], f["cells"]) == (
            1, "202.fcs", "u1", 50_000, len(want),
        )  # fmt: skip
        assert (f["check"]["sha256"], f["check"]["against"]) == ("match", "sources.json")
        assert first["source"] == "sources.json"
    empty = nug.index[nug.weight == 0].tolist()
    if empty:  # a nugget no cell joined holds no rows and names no file
        body = get(client, f"nuggets/1/{empty[0]}/cells")
        assert (body["total"], body["matched"], body["files"]) == (0, 0, [])
        assert body["rows"]["event0"] == [] and len(body["channels"]) == 5


def test_a_clusters_cells_are_its_rows_of_every_events_csv(cells):
    client, settings = cells
    evs = {n: events(settings, n) for n in (1, 2)}
    summary = pd.read_csv(out(settings) / "cluster_summary.csv")
    plot = client.get(f"{API}/runs/r1/plot").json()
    for c in range(1, 13):
        first, rows = whole(client, f"clusters/{c}/cells")
        want = [(n, int(e)) for n in (1, 2) for e in evs[n].event0[evs[n].cluster == c]]
        assert list(zip(rows["file"], rows["event0"], strict=True)) == want  # file, then event0
        assert first["total"] == len(want) == int(summary.cells[summary.cluster == c].sum())
        weights = [w for w, k in zip(plot["nuggets"]["weight"], plot["nuggets"]["cluster"],
                                     strict=True) if k == c]  # fmt: skip
        assert first["total"] == sum(weights)
        held = [(n, int((evs[n].cluster == c).sum())) for n in (1, 2)]
        assert [(f["number"], f["cells"]) for f in first["files"]] == [h for h in held if h[1]]
        assert first["scope"] == {"kind": "cluster", "cluster": c}


# ---- values ---------------------------------------------------------------------------------------


def test_parity_arcsinh_equals_cells_csv(cells):
    """The named parity test: every cell cells.csv samples has, in its cluster's table, the
    arcsinh values cells.csv holds, equal as float64, and the FCS values flowio reads from the
    upload (float32 files sent as the shortest float32 decimal). The CSV export agrees too, and so
    does a nugget's table, which reads only the nugget's cells. The run and the tables are made
    on one machine here: a run moved to another platform can differ in the last bit or two, its
    arcsinh being that platform's math library's."""
    import flowio

    client, settings = cells
    labels = run_json(settings)["labels"]
    cc = pd.read_csv(out(settings) / "cells.csv")
    raw = {}
    for n, (_, uid) in NAMES.items():
        fd = flowio.FlowData(str(upload_path(client, uid)))
        raw[n] = (fd.as_array(preprocess=True), list(fd.pnn_labels))
    for c, part in cc.groupby("cluster"):
        first, rows = whole(client, f"clusters/{c}/cells")
        assert [a["label"] for a in first["arcsinh"]] == labels
        at = {(f, e): i for i, (f, e) in enumerate(zip(rows["file"], rows["event0"], strict=True))}
        pnn = [ch["pnn"] for ch in first["channels"]]
        for _, cell in part.iterrows():
            i = at[(int(cell.file_number), int(cell.event0))]
            assert rows["nugget0"][i] == cell.nugget0
            for j, label in enumerate(labels):
                assert rows["arcsinh"][i][j] == cell[label], (label, cell)
            values, names = raw[int(cell.file_number)]
            for j, p in enumerate(pnn):
                v = values[int(cell.event0), names.index(p)]
                assert np.float32(rows["fcs"][i][j]) == np.float32(v)
                assert rows["fcs"][i][j] == float(str(np.float32(v)))  # a $DATATYPE F file
    c = int(cc.cluster.iloc[0])
    r = client.get(f"{API}/runs/r1/clusters/{c}/cells.csv")
    df = pd.read_csv(io.BytesIO(r.content))
    keyed = df.set_index(["file_number", "event0"])
    for _, cell in cc[cc.cluster == c].iterrows():
        row = keyed.loc[(int(cell.file_number), int(cell.event0))]
        for label in labels:
            assert row[f"arcsinh:{label}"] == cell[label], label
    for _, cell in cc.groupby("file_number").head(5).iterrows():
        _, rows = whole(client, f"nuggets/{int(cell.file_number)}/{int(cell.nugget0)}/cells")
        i = rows["event0"].index(int(cell.event0))
        assert rows["arcsinh"][i] == [cell[label] for label in labels], cell


def test_fcs_values_are_the_ones_flowio_preprocess_gives(tmp_path):
    """The table's file values are flowio's preprocessed ones (what the run read), not the
    DATA segment's: a $PnG gain is divided out and a Time channel scaled by $TIMESTEP, and the
    header's notes say so per channel; a file with a spillover matrix is flagged."""
    import flowio

    from dnapp.core.package import flow, livecells

    raw = np.array([[10.0, 4.0, 100.0], [20.0, 8.0, 300.0], [30.0, 6.0, 200.0]])
    path = tmp_path / "gain.fcs"
    meta = {"p2g": "2.0", "timestep": "0.01", "fil": "run7.fcs",
            "spillover": "2,FL1-A,FL2-A,1,0.1,0,1"}  # fmt: skip
    with path.open("wb") as f:
        flowio.create_fcs(f, raw.ravel(), ["Time", "FL1-A", "FL2-A"], metadata_dict=meta)
    head = flow.fcs_header(path)
    assert head["fil"] == "run7.fcs" and head["spillover"] is True
    assert head["notes"] == ["times $TIMESTEP 0.01", "divided by $P2G 2.0", None]
    # the step as written, Time's index and the file's $DATATYPE, for the table to work Time out
    assert (head["timestep"], head["time"], head["datatype"]) == ("0.01", 0, "F")
    values, spill = livecells.rows_values(path, 3, ["Time", "FL1-A", "FL2-A"], ["", "", ""],
                                          np.array([0, 2]), ["FL2-A", "FL1-A", "Time"])  # fmt: skip
    assert spill is True
    np.testing.assert_allclose(values, [[100.0, 2.0, 0.1], [200.0, 3.0, 0.3]], rtol=1e-6)


def test_a_time_channel_is_named_only_when_its_value_is_stored_value_times_timestep(tmp_path):
    """A Time channel $TIMESTEP 1 leaves as it is, or that preprocess decodes from a log scale
    after scaling it, has no stored value x $TIMESTEP for the table to work out in decimal."""
    import flowio

    from dnapp.core.package import flow

    def header(name: str, step: str, log: bool) -> dict:
        path = tmp_path / name
        with path.open("wb") as f:
            flowio.create_fcs(f, np.array([1.0, 2.0, 3.0, 4.0]), ["Time", "FL1-A"],
                              metadata_dict={"timestep": step})  # fmt: skip
        if log:  # create_fcs writes float data on a linear scale; same length, offsets hold
            data = path.read_bytes()
            assert data.count(b"$P1E/0,0/") == 1
            path.write_bytes(data.replace(b"$P1E/0,0/", b"$P1E/4,1/"))
        return flow.fcs_header(path)

    head = header("log.fcs", "0.01", log=True)
    log = "$P1E 4,1: stored on a log scale, decoded to linear"
    assert head["notes"][0] == f"times $TIMESTEP 0.01; {log}"
    assert (head["time"], head["timestep"]) == (None, None)
    head = header("one.fcs", "1", log=False)
    assert head["notes"][0] is None and (head["time"], head["timestep"]) == (None, None)
    assert header("lin.fcs", "0.01", log=False)["time"] == 0


# ---- distance ---------------------------------------------------------------------------------------


def test_distance_is_measured_in_the_assignment_space(cells):
    """Recomputed here from run.json's Scale stage and nuggets_N.csv: the table's distances
    agree, the tagged centers are 0, every nugget has its center among its cells, and on this
    center method original run each cell's nearest center among its file's nuggets is its own
    nugget's, or one as near to 1e-12 relative. The package assigns with its nearest_index, which
    takes the lowest index on a tie; that module is private, and tests/flow/test_flow_boundary.py
    keeps private library imports out of app/tests, so argmin (also the lowest index on a tie)
    finds the nearest here, and the tolerance absorbs a last-ulp difference in summation order."""
    client, settings = cells
    record = run_json(settings)
    labels = record["labels"]
    mean = np.asarray(record["standardize"]["mean"], dtype=float)
    sd = np.asarray(record["standardize"]["sd"], dtype=float)
    centers = {n: (nuggets(settings, n)[labels].to_numpy(float) - mean) / sd for n in (1, 2)}
    for c in range(1, 13):
        first, rows = whole(client, f"clusters/{c}/cells")
        assert first["distance"]["text"] == SCALED + ORIGINAL
        assert (first["distance"]["space"], first["distance"]["unit"]) == ("scaled", "SD units")
        xs = (np.asarray(rows["arcsinh"], dtype=float) - mean) / sd
        file, nug0 = np.asarray(rows["file"]), np.asarray(rows["nugget0"])
        d = np.empty(len(nug0))
        for n in (1, 2):
            m = file == n
            if not m.any():
                continue
            cs = centers[n]
            d[m] = np.sqrt(((xs[m] - cs[nug0[m]]) ** 2).sum(axis=1))
            best = ((xs[m][:, None, :] - cs[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)
            near = np.sqrt(((xs[m] - cs[best]) ** 2).sum(axis=1))
            assert np.all((best == nug0[m]) | (np.abs(d[m] - near) <= 1e-12 * np.maximum(1, near)))
        center = np.asarray(rows["center"])
        got = np.asarray(rows["distance"], dtype=float)
        np.testing.assert_allclose(got[center == 0], d[center == 0], rtol=1e-12, atol=1e-12)
        assert (got[center > 0] == 0).all() and (d[center > 0] < 1e-6).all()
        for key in {(f, g) for f, g in zip(file, nug0, strict=True)}:
            tagged = center[(file == key[0]) & (nug0 == key[1])]
            assert (tagged > 0).sum() >= 1, key  # its center is one of its cells
            assert set(tagged[tagged > 0]) == {(tagged > 0).sum()}, key  # each names the tie


def test_a_mean_runs_centers_tag_no_cell(cells):
    client, settings = cells
    assert run_json(settings, "r2")["settings"]["center_method"] == "mean"
    first, rows = whole(client, "clusters/1/cells", rid="r2")
    assert rows["center"] is None
    assert first["distance"]["center"] == "mean"
    assert first["distance"]["text"] == SCALED + MEAN
    r = client.get(f"{API}/runs/r2/clusters/1/cells.csv")
    df = pd.read_csv(io.BytesIO(r.content), keep_default_na=False)
    assert set(df.center) == {""}


# ---- sorting, paging, the filter, opening at a cell ------------------------------------------------


def test_sorting_paging_and_the_file_filter(cells):
    client, settings = cells
    c, counts = both(settings)
    path = f"clusters/{c}/cells"
    _, all_rows = whole(client, path)
    _, rows = whole(client, path, sort="distance", order="desc")
    d, f, e = rows["distance"], rows["file"], rows["event0"]
    for i in range(1, len(d)):
        assert d[i - 1] > d[i] or (d[i - 1] == d[i] and (f[i - 1], e[i - 1]) < (f[i], e[i]))
    for sort, col in (("fcs:0", "fcs"), ("arcsinh:0", "arcsinh")):
        _, rows = whole(client, path, sort=sort)
        v = [r[0] for r in rows[col]]
        assert v == sorted(v)
        assert sorted(zip(rows["file"], rows["event0"])) == sorted(
            zip(all_rows["file"], all_rows["event0"])
        )
    pages, offset = [], 0
    while True:
        page = get(client, path, limit=97, offset=offset)
        if not page["rows"]["event0"]:
            break
        pages += page["rows"]["event0"]
        offset += 97
    assert pages == all_rows["event0"]
    body = get(client, path, file=2, limit=1000)
    assert body["matched"] == counts[2] == body["files"][1]["cells"] and body["file"] == 2
    assert set(body["rows"]["file"]) == {2} and body["total"] == sum(counts.values())
    past = get(client, path, offset=sum(counts.values()))
    assert past["rows"]["event0"] == [] and past["matched"] == sum(counts.values())
    url = f"{API}/runs/r1/{path}"
    assert_error(client.get(url, params={"limit": 0}), 422, "invalid_setting", "limit")
    assert_error(client.get(url, params={"limit": 1001}), 422, "invalid_setting", "limit")
    e = assert_error(client.get(url, params={"sort": "bogus"}), 422, "invalid_setting", "sort")
    assert e["message"] == (
        "sort is bogus; it takes file, event, nugget, cluster, distance, fcs:<j> (0 to 4) or "
        "arcsinh:<j> (0 to 2)."
    )
    e = assert_error(client.get(url, params={"order": "up"}), 422, "invalid_setting", "order")
    assert e["message"] == "order is up; it takes asc or desc."
    e = assert_error(client.get(url, params={"file": 9}), 422, "invalid_setting", "file")
    assert e["message"] == (
        f"File 9 holds no cells of cluster {c}; the files that do are 1 (202.fcs), 2 (202-2.fcs)."
    )
    bad = client.get(f"{API}/runs/r1/clusters/0/cells")
    assert_error(bad, 422, "invalid_setting", "cluster")
    bad = client.get(f"{API}/runs/r1/nuggets/1/-1/cells")
    assert_error(bad, 422, "invalid_setting", "nugget0")


def test_a_table_opens_at_the_page_holding_a_cell(cells):
    """The point card's Show its cells opens at the clicked cell: the page holding it, and its
    row in that page."""
    client, settings = cells
    c, _ = both(settings)
    path = f"clusters/{c}/cells"
    _, rows = whole(client, path)
    i = len(rows["event0"]) - 3
    f, e = rows["file"][i], rows["event0"][i]
    page = get(client, path, limit=100, at=e, at_file=f)
    assert (page["offset"], page["at"]) == (i // 100 * 100, i % 100)
    assert (page["rows"]["file"][page["at"]], page["rows"]["event0"][page["at"]]) == (f, e)
    page = get(client, path, limit=50, sort="distance", order="desc", at=e, at_file=f)
    assert (page["rows"]["file"][page["at"]], page["rows"]["event0"][page["at"]]) == (f, e)
    n0 = rows["nugget0"][i]
    page = get(client, f"nuggets/{f}/{n0}/cells", limit=10, at=e)
    assert page["rows"]["event0"][page["at"]] == e
    missing = get(client, path, limit=100, offset=200, at=e, at_file=3 - f if f == 1 else 1)
    assert missing["at"] is None or missing["rows"]["event0"][missing["at"]] != e
    url = f"{API}/runs/r1/{path}"
    assert_error(client.get(url, params={"at": e}), 422, "invalid_setting", "at_file")


# ---- caps, limits, memory, the cache ----------------------------------------------------------------


def test_the_caps_answer_413_naming_the_files(cells, caps):
    client, settings = cells
    c, counts = both(settings)
    total = sum(counts.values())
    url = f"{API}/runs/r1/clusters/{c}/cells"
    cap = max(counts.values())
    caps(cellrows_table_max=cap, cellrows_export_max=None)
    e = assert_error(client.get(url), 413, "too_large", "file")
    assert e["message"] == (
        f"Cluster {c} has {total:,} cells, more than the {cap:,} one table shows on this server. "
        f"Pick one file: 202.fcs {counts[1]:,}, 202-2.fcs {counts[2]:,}."
    )
    body = get(client, f"clusters/{c}/cells", file=1)
    assert body["matched"] == counts[1] and body["limits"]["table_max"] == cap
    big = max(counts, key=counts.get)
    small = min(counts.values()) - 1
    caps(cellrows_table_max=small, cellrows_export_max=None)
    e = assert_error(client.get(url, params={"file": big}), 413, "too_large", "file")
    head = (
        f"{NAMES[big][0]} holds {counts[big]:,} cells of cluster {c}, more than the {small:,} "
        "one table shows on this server"
    )
    assert e["message"] == f"{head}; Download CSV gives them all."
    caps(cellrows_table_max=small, cellrows_export_max=small)
    e = assert_error(client.get(url, params={"file": big}), 413, "too_large", "file")
    assert e["message"] == (
        f"{head}, and more than the {small:,} it exports at once: the run's events_{big}.csv "
        "lists them, and the app run on your own computer (local mode) shows them all."
    )
    e = assert_error(client.get(url + ".csv"), 413, "too_large", "file")
    assert e["message"] == (
        f"The CSV would hold {total:,} cells, more than the {small:,} this server exports at "
        "once. Pick one file."
    )
    # one file picked already, or a nugget's (one file's) cells: no file to pick, so the text
    # names the run's events_N.csv and local mode instead
    one = (
        "this server exports at once, all of them in {name}: the run's events_{n}.csv lists "
        "them, and the app run on your own computer (local mode) exports them all."
    )
    e = assert_error(client.get(url + ".csv", params={"file": big}), 413, "too_large", "file")
    assert e["message"] == (
        f"The CSV would hold {counts[big]:,} cells, more than the {small:,} "
        + one.format(name=NAMES[big][0], n=big)
    )
    nugget = get(client, "nuggets/1/0/cells")["total"]
    caps(cellrows_export_max=nugget - 1)
    e = assert_error(client.get(f"{API}/runs/r1/nuggets/1/0/cells.csv"), 413, "too_large", "file")
    assert e["message"] == (
        f"The CSV would hold {nugget:,} cells, more than the {nugget - 1:,} "
        + one.format(name=NAMES[1][0], n=1)
    )


def test_fills_and_exports_are_limited_per_address(cells, caps):
    client, _ = cells
    service(client).cache.clear()
    caps(cellrows_fills_per_ip_minute=1, cellrows_exports_per_ip_minute=1)
    client.app.state.dn.limits.requests.clear()
    get(client, "nuggets/1/0/cells")
    get(client, "nuggets/1/0/cells", offset=1)  # the same table, from memory: no fill
    r = client.get(f"{API}/runs/r1/nuggets/1/1/cells")
    e = assert_error(r, 429, "rate_limited")
    assert e["message"] == (
        "Too many cells tables read from this address in the last minute; try again later."
    )
    assert int(r.headers["Retry-After"]) > 0
    assert client.get(f"{API}/runs/r1/nuggets/1/0/cells.csv").status_code == 200
    r = client.get(f"{API}/runs/r1/nuggets/1/0/cells.csv")
    e = assert_error(r, 429, "rate_limited")
    assert e["message"] == (
        "Too many cells CSV exports from this address in the last minute; try again later."
    )
    assert int(r.headers["Retry-After"]) > 0
    client.app.state.dn.limits.requests.clear()


def test_a_read_that_would_not_fit_in_memory_answers_503(cells, monkeypatch):
    from dnapp.core.package import flow

    client, _ = cells
    service(client).cache.clear()
    monkeypatch.setattr(flow, "read_memory", lambda *a: (3_000_000_000, 1_000_000_000))
    want = (
        "Reading 202.fcs (upload u1) for its cells needs about 3,000 MB of memory, and the server "
        "has 1,000 MB to spare now; try again in a moment."
    )
    for url in ("nuggets/1/0/cells", "nuggets/1/0/cells.csv"):
        e = assert_error(client.get(f"{API}/runs/r1/{url}"), 503, "busy")
        assert e["message"] == want
    monkeypatch.setattr(flow, "read_memory", lambda *a: (3_000_000_000, None))
    get(client, "nuggets/1/0/cells")  # a server that can't read its free memory reads


def test_a_second_page_is_read_from_memory(cells, monkeypatch):
    client, settings = cells
    c, _ = both(settings)
    service(client).cache.clear()
    count = Counter(monkeypatch)
    get(client, f"clusters/{c}/cells", limit=100)
    assert count.calls == 2  # each file once
    get(client, f"clusters/{c}/cells", limit=100, offset=100)
    get(client, f"clusters/{c}/cells", limit=100, sort="distance", order="desc")
    get(client, f"clusters/{c}/cells", file=2)
    assert client.get(f"{API}/runs/r1/clusters/{c}/cells.csv").status_code == 200
    assert count.calls == 2


def test_a_table_reads_its_own_cells_and_each_events_csv_once(cells, monkeypatch):
    """A nugget's table reads only its own cells from the upload, not every cell the run kept
    from the file, and is admitted on those, within the part of the memory share its read takes
    beside the flow jobs the server runs at once. events_N.csv is read once for each file of a
    table, and not again for a page or the CSV of a table the server keeps."""
    from datanuggets_flow._defaults import FLOW_MEMORY_SHARE
    from datanuggets_flow._pipeline import perfile

    from dnapp.core.config import CELLROWS_READS_AT_ONCE
    from dnapp.core.package import flow, livecells
    from dnapp.features.cellrows import service as cellrows

    client, settings = cells
    ev = events(settings, 1)
    n0 = int(ev.nugget0.value_counts().idxmax())
    want = ev.event0[ev.nugget0 == n0].tolist()
    assert len(want) < len(ev)
    pnn = json.loads((out(settings) / "sources.json").read_text())["files"][0]["pnn"]
    service(client).cache.clear()
    read, needs, shares, parsed = [], [], [], []
    real_values, real_memory, real_events = (
        livecells.rows_values,
        flow.read_memory,
        cellrows._events,
    )

    def rows_values(path, n_events, names, pns, rows, channels=None):
        read.append(np.asarray(rows).tolist())
        return real_values(path, n_events, names, pns, rows, channels)

    def read_memory(*a):
        needs.append(a[:3])
        return real_memory(*a)

    def budget(share):  # None: the free memory unread, so the read goes ahead
        shares.append(share)

    monkeypatch.setattr(livecells, "rows_values", rows_values)
    monkeypatch.setattr(flow, "read_memory", read_memory)
    monkeypatch.setattr(perfile, "memory_budget", budget)
    monkeypatch.setattr(cellrows, "_events", lambda run, n: parsed.append(n) or real_events(run, n))
    assert get(client, f"nuggets/1/{n0}/cells", limit=10)["total"] == len(want)
    assert read == [want] and parsed == [1]
    assert needs and set(needs) == {(50_000, len(pnn), len(want))}
    workers = client.app.state.dn.settings.workers
    assert set(shares) == {FLOW_MEMORY_SHARE / (workers + CELLROWS_READS_AT_ONCE)}
    get(client, f"nuggets/1/{n0}/cells", limit=10, offset=10)
    assert client.get(f"{API}/runs/r1/nuggets/1/{n0}/cells.csv").status_code == 200
    assert len(read) == 1 and parsed == [1]  # kept: nothing read again
    c, _ = both(settings)
    assert client.get(f"{API}/runs/r1/clusters/{c}/cells.csv").status_code == 200
    assert len(read) == 3 and parsed == [1, 1, 2]


def test_a_repeated_channel_name_is_refused_naming_it(cells):
    client, settings = cells
    path = out(settings) / "sources.json"
    text = path.read_text(encoding="utf-8")
    rec = json.loads(text)
    dup = rec["files"][0]["pnn"][2]
    rec["files"][0]["pnn"][3] = dup
    service(client).cache.clear()
    try:
        path.write_text(json.dumps(rec), encoding="utf-8")
        for url in ("nuggets/1/0/cells", "nuggets/1/0/cells.csv"):
            e = assert_error(client.get(f"{API}/runs/r1/{url}"), 409, "wrong_state")
            assert e["message"] == (
                f"202.fcs (upload u1), file 1 of run r1: its channel {dup} appears more than once "
                "among the file's $PnN names, so its values can't be read back by name."
            )
    finally:
        path.write_text(text, encoding="utf-8")


# ---- the CSV ---------------------------------------------------------------------------------------


def test_the_csv_is_formula_safe_and_complete(cells, monkeypatch):
    from dnapp.features.cellrows.service import CellRows

    client, settings = cells
    c, counts = both(settings)
    record, src = run_json(settings), json.loads((out(settings) / "sources.json").read_text())
    r = client.get(f"{API}/runs/r1/clusters/{c}/cells.csv")
    assert r.status_code == 200 and r.headers["content-type"] == "text/csv; charset=utf-8"
    assert r.headers["content-disposition"] == f'attachment; filename="r1-cluster{c}-cells.csv"'
    header = r.text.split("\n", 1)[0].split(",")
    assert header == [
        "file", "file_number", "upload", "sha256", "fcs_event", "event0", "total_events",
        "nugget", "nugget0", "cluster", "distance", "center",
        *[f"fcs:{p}" for p in src["files"][0]["pnn"]],
        *[f"arcsinh:{label}" for label in record["labels"]],
    ]  # fmt: skip
    df = pd.read_csv(io.StringIO(r.text))
    first, rows = whole(client, f"clusters/{c}/cells")
    assert len(df) == first["total"] == sum(counts.values())
    assert (df.fcs_event == df.event0 + 1).all() and (df.nugget == df.nugget0 + 1).all()
    assert (df.total_events == 50_000).all() and (df.cluster == c).all()
    assert df.file.tolist() == [NAMES[n][0] for n in df.file_number]
    assert df.upload.tolist() == [NAMES[n][1] for n in df.file_number]
    sha = {f["number"]: f["sha256"] for f in src["files"]}
    assert df.sha256.tolist() == [sha[n] for n in df.file_number]
    assert df.event0.tolist() == rows["event0"] and df.distance.tolist() == rows["distance"]
    assert df.center.tolist() == [1 if k else 0 for k in rows["center"]]
    r = client.get(f"{API}/runs/r1/clusters/{c}/cells.csv", params={"file": 2})
    assert r.headers["content-disposition"] == (
        f'attachment; filename="r1-cluster{c}-file2-cells.csv"'
    )
    assert set(pd.read_csv(io.BytesIO(r.content)).file_number) == {2}
    r = client.get(f"{API}/runs/r1/nuggets/1/0/cells.csv")
    assert r.headers["content-disposition"] == 'attachment; filename="r1-file1-nugget1-cells.csv"'
    real = CellRows.sources

    def formula(self, s, ws, run):  # upload names are sanitized; a record could still say this
        rec = copy.deepcopy(real(self, s, ws, run))
        for f in rec["files"]:
            f["name"] = "=" + f["name"]
        return rec

    monkeypatch.setattr(CellRows, "sources", formula)
    text = client.get(f"{API}/runs/r1/clusters/{c}/cells.csv").text
    lines = text.split("\n")
    assert lines[1].startswith("'=202.fcs,1,u1,") and lines[-2].startswith("'=202-2.fcs,2,u2,")


def test_the_csv_checks_every_file_before_it_starts(cells, monkeypatch):
    """A file that fails its check refuses the CSV as a JSON error before any byte of it; a read
    that fails once the CSV has started ends it unfinished, never with an error row."""
    client, settings = cells
    c, counts = both(settings)
    url = f"{API}/runs/r1/clusters/{c}/cells.csv"
    path = upload_path(client, "u2")
    data = path.read_bytes()
    try:
        path.write_bytes(data + b"\0")
        e = assert_error(client.get(url), 409, "wrong_state")
        assert e["message"] == (
            "202-2.fcs (upload u2), file 2 of run r1, isn't the file the run read: its size "
            "differs from the run's record (sources.json)."
        )
    finally:
        path.write_bytes(data)
    service(client).cache.clear()
    count = Counter(monkeypatch, fail_at=2)
    r = client.get(url)
    assert r.status_code == 200 and count.calls == 2
    lines = r.text.split("\n")
    assert len(lines) == 1 + counts[1] + 1  # the header and file 1's rows, each ended
    assert all(line.startswith("202.fcs,1,") for line in lines[1:-1]) and lines[-1] == ""
    assert "went away" not in r.text


def poll_health(client, threads) -> float:
    worst = 0.0
    while any(t.is_alive() for t in threads):
        t0 = time.perf_counter()
        assert client.get(f"{API}/health").status_code == 200
        worst = max(worst, time.perf_counter() - t0)
        time.sleep(0.05)
    for t in threads:
        t.join()
    return worst


def test_health_stays_fast_while_a_table_fills(cells, monkeypatch):
    """S5: the event loop stays free while a table reads its files, and a second request for
    the same table waits for the first and reads nothing."""
    client, settings = cells
    c, _ = both(settings)
    service(client).cache.clear()
    count = Counter(monkeypatch, sleep=0.5)
    got = []
    url = f"{API}/runs/r1/clusters/{c}/cells"
    threads = [threading.Thread(target=lambda: got.append(client.get(url))) for _ in range(2)]
    for t in threads:
        t.start()
    worst = poll_health(client, threads)
    assert [r.status_code for r in got] == [200, 200]
    assert got[0].json()["rows"] == got[1].json()["rows"]
    assert count.calls == 2  # one read of each file, not two
    assert worst < 1.0, worst


def test_health_stays_fast_while_a_csv_streams(cells, monkeypatch):
    client, settings = cells
    c, counts = both(settings)
    service(client).cache.clear()
    count = Counter(monkeypatch, sleep=0.5)
    got = []
    url = f"{API}/runs/r1/clusters/{c}/cells.csv"
    threads = [threading.Thread(target=lambda: got.append(client.get(url)))]
    threads[0].start()
    worst = poll_health(client, threads)
    assert got[0].status_code == 200 and count.calls == 2
    assert len(got[0].text.split("\n")) == 1 + sum(counts.values()) + 1
    assert worst < 1.0, worst


# ---- runs made before sources.json, and refusals (last: they delete the gate and an upload) ---------


def test_an_old_run_is_traced_through_its_gate(cells, monkeypatch):
    from dnapp.core.package import flow

    client, settings = cells
    src, aside = out(settings) / "sources.json", out(settings) / "sources.json.aside"
    fresh = get(client, "nuggets/1/0/cells", limit=1000)
    sizes = {f["number"]: f["size"] for f in json.loads(src.read_text())["files"]}
    src.rename(aside)
    try:
        service(client).cache.clear()
        page = get(client, "nuggets/1/0/cells", limit=1000)
        assert page["source"] == "gate" and page["rows"] == fresh["rows"]
        assert page["files"][0]["check"]["against"] == "gates.json"
        pre = (
            "Run r1 was made before runs kept a record of their files (sources.json), and its "
            "gate g1 records"
        )
        uploads = client.app.state.dn.uploads
        real_find = uploads.find

        def grown(ws, uid):
            rec = real_find(ws, uid)
            return dict(rec, bytes=rec["bytes"] + 1) if rec and uid == "u2" else rec

        monkeypatch.setattr(uploads, "find", grown)
        e = assert_error(client.get(f"{API}/runs/r1/nuggets/1/0/cells"), 409, "wrong_state")
        assert e["message"] == (
            f"{pre} file 2 as 202-2.fcs ({sizes[2]:,} bytes), which isn't upload u2 (202-2.fcs, "
            f"{sizes[2] + 1:,} bytes), so its cells can't be traced to the uploads."
        )
        monkeypatch.setattr(uploads, "find", real_find)
        real_entries = flow.gate_entries
        monkeypatch.setattr(flow, "gate_entries", lambda folder: real_entries(folder)[:1])
        e = assert_error(client.get(f"{API}/runs/r1/nuggets/1/0/cells"), 409, "wrong_state")
        assert (
            e["message"]
            == f"{pre} 1 file for 2 uploads, so its cells can't be traced to the uploads."
        )
    finally:
        aside.rename(src)


def test_refusals_name_the_file_by_its_upload(cells):
    client, settings = cells
    texts = []

    def refused(path: str, status: int, code: str) -> str:
        r = client.get(f"{API}/runs/{path}")
        texts.append(r.text)
        return assert_error(r, status, code)["message"]

    refused("r9/clusters/1/cells", 404, "not_found")
    assert refused("r1/nuggets/3/0/cells", 404, "not_found") == (
        "Run r1 has no file 3 among the files it clustered."
    )
    n = len(nuggets(settings, 1))
    assert refused(f"r1/nuggets/1/{n}/cells", 404, "not_found") == (
        f"File 1 of run r1 has {n} nuggets, numbered 0 to {n - 1} in nuggets_1.csv; there is no "
        f"nugget0 {n}."
    )
    assert refused("r1/clusters/13/cells", 404, "not_found") == (
        "Run r1 has clusters 1 to 12; there is no cluster 13."
    )
    path = upload_path(client, "u1")
    data = path.read_bytes()
    changed = "202.fcs (upload u1), file 1 of run r1, isn't the file the run read: its {} differs"
    try:
        path.write_bytes(data + b"\0")
        assert refused("r1/nuggets/1/0/cells", 409, "wrong_state").startswith(
            changed.format("size")
        )
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        msg = refused("r1/nuggets/1/0/cells", 409, "wrong_state")
        assert msg == changed.format("SHA-256") + " from the run's record (sources.json)."
    finally:
        path.write_bytes(data)
    fresh = get(client, "nuggets/1/0/cells", limit=1000)
    src, aside = out(settings) / "sources.json", out(settings) / "sources.json.aside"
    src.rename(aside)
    try:
        service(client).cache.clear()
        page = get(client, "nuggets/1/0/cells", limit=1000)
        assert page["source"] == "gate" and page["rows"] == fresh["rows"]
        assert client.delete(f"{API}/flow/gates/g1").status_code == 204
        service(client).cache.clear()
        assert refused("r1/nuggets/1/0/cells", 409, "wrong_state") == (
            "Run r1 was made before runs kept a record of their files (sources.json), and its gate "
            "g1 has been deleted, so its cells can't be traced to the uploads."
        )
    finally:
        aside.rename(src)
    assert get(client, "nuggets/1/0/cells", limit=1000)["rows"] == fresh["rows"]
    assert client.delete(f"{API}/uploads/u1").status_code == 204
    assert refused("r1/nuggets/1/0/cells", 409, "wrong_state") == (
        "202.fcs (upload u1), file 1 of run r1, is no longer in this workspace, so its cells "
        "can't be read back. Upload it again and make the run again."
    )
    for text in texts:
        assert_no_paths(text, settings.data_dir)
