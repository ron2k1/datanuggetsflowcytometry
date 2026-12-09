"""features/cellrows' parts on small arrays and real temp files: the caps, the sort keys and the
row order (ties and NaN), the number formats, each file's values by its own float32 check on a
page and in the CSV, a page cut from a filled table, the distance and its center tag (every cell
tied at a center), the Scale stage's shapes, the cache's byte budget, sources.json (the gate's
entries asked for only when it can't be read), the CSV's formula guard, and the package's file
check."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dnapp.core import run_sources
from dnapp.core.config import LOCAL_CAPS, TRIAL_CAPS, Caps
from dnapp.core.errors import ApiError
from dnapp.core.http import safe_cell
from dnapp.core.package import flow
from dnapp.features.cellrows import page, service, values
from dnapp.features.cellrows.service import CellRows, Filled, Run, Scope

WS = SimpleNamespace(id="local")


def test_the_cells_caps_are_plain_numbers():
    """The table cap is a plain int in both modes (the local caps switch every int | None cap
    off, and this one is not among them); the export cap and the two rates are off locally."""
    assert Caps().cellrows_table_max == TRIAL_CAPS.cellrows_table_max == 200_000
    assert LOCAL_CAPS.cellrows_table_max == 1_000_000
    assert TRIAL_CAPS.cellrows_export_max == 500_000
    assert (TRIAL_CAPS.cellrows_fills_per_ip_minute, TRIAL_CAPS.cellrows_exports_per_ip_minute) == (
        30,
        6,
    )
    for name in ("cellrows_export_max", "cellrows_fills_per_ip_minute",
                 "cellrows_exports_per_ip_minute"):  # fmt: skip
        assert getattr(LOCAL_CAPS, name) is None, name


def test_sort_keys():
    assert values.sort_key("file", 5, 3) == ("file", None)
    assert values.sort_key("distance", 5, 3) == ("distance", None)
    assert values.sort_key("fcs:4", 5, 3) == ("fcs", 4)
    assert values.sort_key("arcsinh:2", 5, 3) == ("arcsinh", 2)
    for bad in ("fcs:5", "arcsinh:3", "stored:0", "fcs:-1", "fcs:", "file:1", "Distance"):
        with pytest.raises(ApiError) as e:
            values.sort_key(bad, 5, 3)
        assert (e.value.status, e.value.param) == (422, "sort"), bad
    with pytest.raises(ApiError) as e:
        values.sort_key("arcsinh:0", 5, 0)
    assert e.value.message == (
        "sort is arcsinh:0; it takes file, event, nugget, cluster, distance, fcs:<j> (0 to 4)."
    )


def test_the_order_breaks_ties_by_file_then_event_and_puts_nan_last():
    key = np.array([2.0, np.nan, 1.0, 2.0, np.nan, 1.0])
    file = np.array([2, 1, 1, 1, 1, 2])
    event0 = np.array([5, 9, 3, 7, 1, 0])
    assert values.order_rows(key, file, event0, False).tolist() == [2, 5, 3, 0, 4, 1]
    assert values.order_rows(key, file, event0, True).tolist() == [3, 0, 2, 5, 4, 1]


def test_the_number_formats():
    # CD4 of event 55,046 of 190.fcs as the file stores it (float32); a float64 column
    x = np.array([[53437.6328125, 0.1], [np.nan, 0.2]])
    f32 = values.float32_columns(x)
    assert f32.tolist() == [True, False]
    assert values.json_rows(x, f32) == [[53437.633, 0.1], [None, 0.2]]
    assert values.csv_number(53437.6328125, True) == "53437.633"
    assert values.csv_number(0.1, False) == "0.1"
    assert values.csv_number(float("nan"), True) == "" == values.csv_number(float("nan"), False)
    assert values.full(np.array([[np.inf, 1.5]])) == [[None, 1.5]]
    assert values.float32_columns(np.empty((0, 3))).tolist() == [True, True, True]


def test_a_time_channel_is_its_stored_value_times_timestep_in_decimal():
    """flowio's preprocess gives stored value x float($TIMESTEP) in float64; the table shows the
    stored value's shortest decimal times $TIMESTEP as the header writes it."""
    # an integer file's ticks (Aurora's Time; one past float32's 2**24, as a 32-bit int file holds)
    ticks = np.array([0, 1, 1036, 16777215, 123456789], dtype=float)
    assert (ticks * 0.0001)[2] == 0.10360000000000001  # flowio's product
    got = values.timestep_values(ticks * 0.0001, "0.0001", "I")
    assert got.tolist() == [0.0, 0.0001, 0.1036, 1677.7215, 12345.6789]
    # a float32 file's stored values (HIV 0001.FCS: Time 0.1 at $TIMESTEP 0.01)
    stored = np.array([0.1, 12.34, 3.0], dtype=np.float32).astype(float)
    assert values.timestep_values(stored * 0.01, "0.01", "F").tolist() == [0.001, 0.1234, 0.03]
    # a $DATATYPE D file's value stays: its stored 0.10000000149011613 times 0.01 gives the
    # float64 float32 0.1's does, and 4096567620.0000005 times 0.0001 the one 4096567620's does
    near = np.array([0.10000000149011613 * 0.01])
    assert near.tolist() == (stored[:1] * 0.01).tolist()
    assert values.timestep_values(near, "0.01", "F").tolist() == [0.001]
    assert values.timestep_values(near, "0.01", "D").tolist() == near.tolist()
    whole = np.array([4096567620.0000005 * 0.0001])
    assert whole.tolist() == [4096567620 * 0.0001]
    assert values.timestep_values(whole, "0.0001", "I").tolist() == [409656.762]
    assert values.timestep_values(whole, "0.0001", "D").tolist() == whole.tolist()
    # a product past 2**53 before its rounding stays (tick 75 at a 15-digit step: worked as
    # 75 x 123456789012345 in float64 it would be 92.59259175925877)
    many = np.array([75 * 1.23456789012345])
    assert values.timestep_values(many, "1.23456789012345", "I").tolist() == [92.59259175925875]
    # so does a float32 whose shortest decimal needs more places than 10 ** 22 gives exactly
    tiny = np.array([float(np.float32(1.2345678e-15)) * 0.01])
    assert values.timestep_values(tiny, "0.01", "F").tolist() == tiny.tolist()
    # a step written another way (CytoFLEX LX's 2E-5; 1E3)
    assert values.timestep_values(np.array([3.0]) * 2e-05, " 2E-5 ", "I").tolist() == [6e-05]
    assert values.timestep_values(np.array([3.0]) * 1e3, "1E3", "I").tolist() == [3000.0]
    # NaN, and a value no stored value times the step gives, stay as they are
    odd = np.array([np.nan, 0.123456789123])
    assert np.array_equal(values.timestep_values(odd, "0.0001", "F"), odd, equal_nan=True)
    # a step that is not a positive number, or not an exact one (past 16 digits or 22 places,
    # or past what a float64 holds) changes nothing, and raises nothing
    for step in ("0", "-0.01", "x", "", "nan", "inf", "2e308", "1e309", "1e1000000", "1e-30",
                 "0.12345678901234567"):  # fmt: skip
        assert values.timestep_values(ticks, step, "I").tolist() == ticks.tolist(), step
    start = time.perf_counter()  # read from its digits, never built as an integer
    assert values.timestep_values(ticks, "1e100000000", "I").tolist() == ticks.tolist()
    assert time.perf_counter() - start < 1.0


def test_every_time_value_it_changes_is_the_decimal_product():
    """Against Python's Decimal on seeded ticks (an I file's, up to 2**32) and float32s (an F
    file's, 2**-32 to 2**31 of either sign): each value is the stored value (a whole number as
    itself, a float32 as its shortest decimal) times the step, rounded once, or flowio's."""
    rng = np.random.default_rng(8)
    ticks = rng.integers(0, 2**32, 4000).astype(float)
    bits = rng.integers(0x2F800000, 0x4F000000, 4000).astype(np.uint32)
    f32 = bits.view(np.float32).astype(float) * rng.choice([-1.0, 1.0], 4000)

    def text(x: float, kind: str) -> str:
        return str(int(x)) if kind == "I" or x == int(x) else str(np.float32(x))

    exact = 0
    for step in ("0.01", "0.0001", "2E-5", "0.000976563", "0.5", "1.23456789012345"):
        for stored, kind in ((ticks, "I"), (f32, "F")):
            flowio = stored * float(step)
            got = values.timestep_values(flowio, step, kind)
            want = np.array([float(Decimal(text(x, kind)) * Decimal(step)) for x in stored])
            assert np.all((got == want) | (got == flowio)), (step, kind)
            exact += int(((got == want) & (got != flowio)).sum())
    assert exact > 20000  # most of the 48,000 change, so the check above is not vacuous


def test_scale_of_reads_the_stage_only_when_recorded():
    """A run with the Scale stage records it as a dict; false, null, a bare true or no key at
    all (a run from before the stage) clustered on the transform's values."""
    got = values.scale_of({"standardize": {"mean": [1, 2], "sd": [3, 4], "ddof": 0}})
    assert [a.tolist() for a in got] == [[1.0, 2.0], [3.0, 4.0]]
    assert got[0].dtype == np.float64
    for rec in ({"standardize": False}, {"standardize": None}, {"standardize": True}, {}):
        assert values.scale_of(rec) is None, rec


def test_safe_cell_guards_formulas_and_keeps_numbers():
    assert safe_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("+x") == "'+x" and safe_cell("\tx") == "'\tx"
    for number in ("-2.5", "+1", "-inf", "-nan", "1e5"):
        assert safe_cell(number) == number
    assert safe_cell("202.fcs") == "202.fcs"


# ---- a run, a table and a page on small arrays ------------------------------------------------


def make_run(tmp_path, method: str = "original", scale=None) -> Run:
    return Run(rid="r1", out=tmp_path, created="2026-12-01T00:00:00Z", channels=["A", "B"],
               labels=["a (A)", "b (B)"], cof=np.array([5.0, 5.0]), scale=scale, method=method,
               kept={1: "x.fcs", 2: "y.fcs"}, k=3)  # fmt: skip


def make_filled(n: int = 5, stats=None, fcs=None) -> Filled:
    file = np.array([1, 1, 1, 2, 2][:n] + [2] * max(0, n - 5))
    event0 = np.arange(n) * 10
    if fcs is None:
        fcs = np.column_stack([np.arange(n, 0, -1), np.arange(n), np.zeros(n)]).astype(float)
    f32 = {k: values.float32_columns(fcs[file == k]) for k in (1, 2) if (file == k).any()}
    return Filled(total=n, counts={1: int((file == 1).sum()), 2: int((file == 2).sum())},
                  files={}, columns=[{"pnn": f"P{j}"} for j in range(fcs.shape[1])], f32=f32,
                  file=file, event0=event0, nugget0=np.zeros(n, dtype=np.int64),
                  cluster=np.ones(n, dtype=np.int64), distance=np.linspace(1, 0, n),
                  center=np.zeros(n, dtype=np.int64), fcs=fcs, arcsinh=np.arcsinh(fcs[:, :2] / 5),
                  stats=stats or {})  # fmt: skip


BY = {
    n: {"number": n, "name": f"{x}.fcs", "upload": f"u{n}", "n_events": 50, "sha256": "ab" * 32,
        "size": 9, "pnn": ["A", "B", "T"], "pns": ["", "", ""]}
    for n, x in ((1, "x"), (2, "y"))
}  # fmt: skip


def test_a_page_is_cut_from_the_sorted_table(tmp_path):
    run, filled = make_run(tmp_path), make_filled()
    counts, record = {1: 3, 2: 2}, {"from": "sources.json"}

    def cut(**ask):
        return page.body(run, Scope(cluster=1), 1, page.Ask(**ask), filled, counts, BY, record,
                         LOCAL_CAPS, 1_000)  # fmt: skip

    assert cut(offset=3, limit=2)["rows"]["event0"] == [30, 40]
    assert cut(offset=5, limit=2)["rows"]["event0"] == []
    assert cut(sort="fcs:0", limit=2)["rows"]["event0"] == [40, 30]
    body = cut(sort="distance", order="desc", limit=2, at=30, at_file=2)
    assert (body["offset"], body["at"], body["rows"]["event0"]) == (2, 1, [20, 30])
    body = cut(file=2, limit=10)
    assert (body["matched"], body["total"], body["rows"]["file"]) == (2, 5, [2, 2])
    by = {**BY, 2: {**BY[2], "pnn": ["B", "A"], "pns": ["", ""]}}  # file 2 lacks T
    first = service.first_file(run, Scope(cluster=1), by, [1, 2])
    assert (first["pnn"], first["keep"]) == (["A", "B"], [0, 1])
    columns = service.columns_of(run, service.first_file(run, Scope(cluster=1), BY, [1, 2]))
    assert [c["label"] for c in columns] == ["a (A)", "b (B)", "T"]
    assert [c["clustered"] for c in columns] == [0, 1, None]
    assert body["transform"] == "arcsinh" and body["distance"]["space"] == "arcsinh"
    assert body["distance"]["unit"] == "arcsinh units"
    assert [a["cofactor"] for a in body["arcsinh"]] == [5.0, 5.0]


def test_each_file_writes_its_values_by_its_own_float32_check(tmp_path):
    """A file's values go out as the shortest float32 decimal when every one of its cells in the
    table survives a float32 round trip, whatever the table's other files hold: on a page of the
    whole table, of that file alone, and in the CSV written from the kept table, as the CSV read
    file by file writes them. Here file 1 holds 190.fcs's CD4 of event 55,046 (float32) and file
    2 a float64 value."""
    from dnapp.features.cellrows import csvout

    fcs = np.array([[53437.6328125, 1.0], [1.5, 2.0], [2.5, 3.0], [0.1, 4.0], [2.0, 5.0]])
    run, filled = make_run(tmp_path), make_filled(fcs=fcs)
    assert {k: v.tolist() for k, v in filled.f32.items()} == {1: [True, True], 2: [False, True]}
    counts, record = {1: 3, 2: 2}, {"from": "sources.json"}

    def cut(**ask):
        return page.body(run, Scope(cluster=1), 1, page.Ask(**ask), filled, counts, BY, record,
                         LOCAL_CAPS, 1_000)["rows"]["fcs"]  # fmt: skip

    want = [[53437.633, 1.0], [1.5, 2.0], [2.5, 3.0], [0.1, 4.0], [2.0, 5.0]]
    assert cut() == want
    assert cut(file=1) == want[:3] and cut(file=2) == want[3:]
    assert cut(sort="fcs:0", order="desc", limit=3) == [want[0], want[2], want[4]]
    kept = replace(filled, files={n: {"number": n} for n in (1, 2)})  # both files read
    text = b"".join(csvout.stream(None, run, Scope(cluster=1), None, None, counts, BY, {}, kept))
    lines = text.decode().split("\n")
    assert lines[0].split(",")[12] == "fcs:P0" and lines[-1] == ""
    assert [line.split(",")[12] for line in lines[1:-1]] == [
        "53437.633",
        "1.5",
        "2.5",
        "0.1",
        "2.0",
    ]


def test_a_time_channel_reads_as_its_stored_value_times_timestep(tmp_path):
    """read_file gives a Time channel as its stored ticks times $TIMESTEP worked in decimal, as
    the table shows, sorts and writes it; the arcsinh and the distance, had the run clustered
    Time, take flowio's float64 product as the run did."""
    from types import SimpleNamespace

    import flowio

    ticks = np.array([[1036.0, 4.0, 100.0], [7.0, 8.0, 300.0], [123.0, 6.0, 200.0]])
    path = tmp_path / "t.fcs"
    with path.open("wb") as f:
        flowio.create_fcs(
            f, ticks.ravel(), ["Time", "A", "B"], metadata_dict={"timestep": "0.0001"}
        )
    run = replace(make_run(tmp_path), channels=["Time", "A"], labels=["t (Time)", "a (A)"])
    pd.DataFrame({"nugget0": [0], "t (Time)": [0.0], "a (A)": [0.0], "weight": [3],
                  "cluster": [1]}).to_csv(tmp_path / "nuggets_1.csv", index=False)  # fmt: skip
    src = {"number": 1, "name": "t.fcs", "upload": "u1", "n_events": 3, "pnn": ["Time", "A", "B"],
           "pns": ["", "", ""]}  # fmt: skip
    rows = (np.array([0, 1, 2]), np.zeros(3, dtype=np.int64), np.ones(3, dtype=np.int64))
    got = CellRows(SimpleNamespace(workers=1)).read_file(run, src, path, ["B", "Time", "A"], rows)
    assert got["fcs"][:, 1].tolist() == [0.1036, 0.0007, 0.0123]
    assert got["fcs"][:, [0, 2]].tolist() == ticks[:, [2, 1]].tolist()
    product = ticks[:, 0] * 0.0001  # flowio's: 0.10360000000000001 for the first
    assert product[0] != 0.1036
    assert got["arcsinh"][:, 0].tolist() == np.arcsinh(product / 5.0).tolist()


def test_every_cell_at_a_center_is_tagged_with_the_tie(tmp_path):
    """Two events with the same values both sit at their nugget's center: both are tagged, each
    with the tie's count, and their distance is 0. A mean center tags no cell."""
    pd.DataFrame({"nugget0": [0, 1], "a (A)": [1.0, 5.0], "b (B)": [2.0, 5.0], "weight": [3, 2],
                  "cluster": [1, 2]}).to_csv(tmp_path / "nuggets_1.csv", index=False)  # fmt: skip
    run = make_run(tmp_path, scale=(np.array([1.0, 1.0]), np.array([2.0, 2.0])))
    arcs = np.array([[1.0, 2.0], [1.0, 2.0 + 1e-12], [3.0, 2.0], [5.0, 5.0], [6.0, 5.0]])
    nugget0 = np.array([0, 0, 0, 1, 1])
    d, center = service._distances(run, 1, arcs, nugget0)
    assert center.tolist() == [2, 2, 0, 1, 0]
    assert d.tolist() == [0.0, 0.0, 1.0, 0.0, 0.5]  # in SD units: (3 - 1) / 2, (6 - 5) / 2
    d, center = service._distances(replace(run, method="mean"), 1, arcs, nugget0)
    assert center is None and d[2] == 1.0 and 0 < d[1] < 1e-11


def test_the_cache_evicts_by_bytes_and_forgets_a_deleted_run(tmp_path, monkeypatch):
    size = make_filled().nbytes
    monkeypatch.setattr(service, "CELLROWS_CACHE_BYTES", 3 * size)
    svc = CellRows(None)
    keys = [("local", f"r{i}", "t", Scope(cluster=1), None) for i in range(5)]
    for k in keys[:3]:
        svc.keep(k, make_filled())
    assert list(svc.cache) == keys[:3]
    assert svc.cached(keys[0]) is not None  # used: now the most recent
    svc.keep(keys[3], make_filled())
    assert list(svc.cache) == [keys[2], keys[0], keys[3]]
    svc.keep(keys[4], make_filled(40))  # over the budget alone: served, not kept
    assert keys[4] not in svc.cache
    svc.run_deleted(WS, "r0")
    assert list(svc.cache) == [keys[2], keys[3]]
    assert svc.run_in_use(WS, "r2") is None
    path = tmp_path / "x.fcs"
    path.write_bytes(b"12345")
    st = path.stat()
    svc.keep(keys[1], make_filled(stats={str(path): (st.st_size, st.st_mtime_ns)}))
    assert svc.cached(keys[1]) is not None
    path.write_bytes(b"123456")  # the file changed on disk: the table is read again
    assert svc.cached(keys[1]) is None and keys[1] not in svc.cache


# ---- sources.json and the file check ---------------------------------------------------------------

ENTRY = {"number": 1, "name": "x.fcs", "size": 9, "sha256": "ab" * 32, "n_events": 50,
         "pnn": ["A", "B"], "pns": ["", "CD4"]}  # fmt: skip


def test_sources_json_round_trips(tmp_path):
    assert run_sources.read(tmp_path, "r1") is None
    run_sources.write(tmp_path, "g1", [ENTRY], ["u1"])
    got = run_sources.read(tmp_path, "r1")
    want = [{**ENTRY, "upload": "u1"}]
    assert got == {"schema": "dnapp-run-sources/1", "gate": "g1", "files": want,
                   "from": "sources.json"}  # fmt: skip
    gate = run_sources.from_gate("g1", [ENTRY], ["u1"])
    assert gate == {**got, "from": "gates.json"}
    assert run_sources.events(tmp_path) == {1: 50}
    asked = []  # the gate's entries are asked for only when sources.json can't give the counts
    assert run_sources.events(tmp_path, lambda: asked.append(1) or [ENTRY]) == {1: 50}
    assert asked == []
    with pytest.raises(ValueError):
        run_sources.from_gate("g1", [ENTRY], ["u1", "u2"])
    (tmp_path / "sources.json").write_text('{"schema": "other/1"}', encoding="utf-8")
    with pytest.raises(ApiError) as e:
        run_sources.read(tmp_path, "r1")
    assert e.value.code == "wrong_state"
    assert e.value.message == "Run r1's sources.json is not a dnapp-run-sources/1 record."
    # unreadable: the gate's entries, asked for once; none to give: no counts
    assert run_sources.events(tmp_path, lambda: asked.append(1) or [ENTRY]) == {1: 50}
    assert asked == [1]
    assert run_sources.events(tmp_path, lambda: None) == {} == run_sources.events(tmp_path)


def test_file_check_names_what_differs(tmp_path):
    path = tmp_path / "x.fcs"
    path.write_bytes(b"some bytes")
    sha = hashlib.sha256(b"some bytes").hexdigest()
    assert flow.file_check(path, 10, sha) == "match"
    assert flow.file_check(tmp_path / "gone.fcs", 10, sha) == "missing"
    assert flow.file_check(path, 11, sha) == "size"
    path.write_bytes(b"some byteZ")
    assert flow.file_check(path, 10, sha) == "sha256"


def test_center_method_reads_as_the_package_loads_it():
    assert flow.center_method({"center_method": "original"}) == "original"
    assert flow.center_method({"center_method": "random"}) == "random"
    assert flow.center_method({}) == "mean"  # a record from before the method was recorded
