"""A report's life through HTTP (contract section 3.8) on a real flow run of 202's recorded events
(Zenodo 22079206): its job and JSON, the PDF's download and name, the lists it is in, every
refusal with its field, the caps, a cancel, deletes, the run's delete, the boot's cleanup, a gate
deleted before the report, and a run with no sampled cells. report.json is held against the
numbers the box plots tab computes from GET /runs/{rid}/plot and /cells, in Python and in Node.

A module fixture uploads 202 twice, gates it, makes flow run r1 (two groups, sampled cells) and
report p1 of two comparisons on a server it then stops; each test starts its own server on a copy
of that data folder, with the caps it tests. A copy with no job workers keeps every new job
queued, which is how a test holds a report active."""

from __future__ import annotations

import json
import re
import shutil

import pytest

from dnapp.core.config import REPORT_NUMBERS, REPORT_PDF, REPORT_STEPS
from dnapp.core.payload import read_json
from dnapp.features.report import jsfmt as F
from dnapp.features.report import numbers, stats, worker
from pdftext import read
from testkit import (
    API,
    JOB_KEYS,
    assert_error,
    assert_no_paths,
    make_settings,
    new_client,
    upload,
    wait_job,
)
from webjs import NODE, node_runner, same

SMALL = {"dn_num1": 1500, "dn_num2": 150, "k": 12, "tsne": False}
RUN = {"gate_id": "g1", "pops": [[1], [1, 2]], "groups": ["ctrl", "case"], "cells_per_file": 300,
       **SMALL}  # fmt: skip
TWO = [{"a": [3, 1], "b": [6]}, {"a": [5], "b": "rest"}]
REPORTS = f"{API}/runs/r1/reports"
REPORT_KEYS = {
    "id", "run_id", "status", "created", "job", "title", "request", "progress", "pages", "bytes",
    "error", "url",
}  # fmt: skip
URLS = ("/runs/r1/reports", "/runs/r1/reports/p1", "/runs/r1/reports/p1/report.pdf", "/workspace")


@pytest.fixture(scope="module")
def base(tmp_path_factory, fcs_202):
    settings = make_settings(tmp_path_factory.mktemp("report-base"))
    with new_client(settings) as c:
        for _ in range(2):
            assert upload(c, fcs_202).status_code == 201
        r = c.post(f"{API}/flow/gates", json={"uploads": ["u1", "u2"], "settings": {}})
        assert wait_job(c, r.json()["job"]["id"])["status"] == "done"
        r = c.post(f"{API}/flow/runs", json=RUN)
        assert r.status_code == 202, r.text
        assert wait_job(c, r.json()["job"]["id"])["status"] == "done"
        manifest = c.get(f"{API}/runs/r1").json()
        plot = c.get(f"{API}/runs/r1/plot").json()
        cells = c.get(f"{API}/runs/r1/cells").json()
        posted = c.post(REPORTS, json={"title": "  Spleen, day 3  ", "comparisons": TWO})
        assert posted.status_code == 202, posted.text
        job = wait_job(c, posted.json()["job"]["id"])
        got = {u: c.get(API + u) for u in URLS}
        got["job"] = c.get(f"{API}/jobs/{job['id']}")
    folder = settings.data_dir / "ws" / "local" / "reports" / "p1"
    return {
        "data": settings.data_dir,
        "manifest": manifest,
        "plot": plot,
        "cells": cells,
        "posted": posted.json(),
        "job": job,
        "got": got,
        "numbers": json.loads((folder / REPORT_NUMBERS).read_text(encoding="utf-8")),
        "pdf": (folder / REPORT_PDF).read_bytes(),
    }


@pytest.fixture
def on_copy(base, tmp_path):
    """on_copy(workers=1, **caps) -> a started client on a copy of base's data folder."""
    clients = []

    def start(workers: int = 1, **caps):
        settings = make_settings(tmp_path, workers=workers, caps=caps)
        shutil.copytree(base["data"], settings.data_dir)
        client = new_client(settings)
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for c in clients:
        c.__exit__(None, None, None)


def ws_dir(c):
    return c.app.state.dn.settings.data_dir / "ws" / "local"


def jobs(c) -> list[dict]:
    return c.get(f"{API}/jobs").json()["jobs"]


def post(c, comparisons=TWO, title=None, rid="r1"):
    return c.post(f"{API}/runs/{rid}/reports", json={"title": title, "comparisons": comparisons})


def test_a_report_is_made_listed_and_downloaded(base):
    posted, job, got = base["posted"], base["job"], base["got"]
    assert set(posted) == {"job", "report"}
    assert set(posted["job"]) == JOB_KEYS and posted["job"]["kind"] == "report"
    made = posted["report"]
    assert set(made) == REPORT_KEYS
    assert made["status"] in ("queued", "running") and made["url"] is None
    assert (made["id"], made["run_id"], made["job"]) == ("p1", "r1", job["id"])
    assert made["title"] == "Spleen, day 3"  # stripped
    assert made["request"] == {"comparisons": [{"a": [1, 3], "b": [6]}, {"a": [5], "b": "rest"}]}
    assert job["status"] == "done" and got["job"].json()["status"] == "done"
    one = got["/runs/r1/reports/p1"].json()
    assert got["/runs/r1/reports"].json() == {"run_id": "r1", "reports": [one]}
    assert got["/workspace"].json()["reports"] == [one]
    assert one["status"] == "done" and one["error"] is None
    assert one["url"] == f"{API}/runs/r1/reports/p1/report.pdf"
    assert (one["pages"], one["bytes"]) == (base["numbers"]["pages"], len(base["pdf"]))
    r = got["/runs/r1/reports/p1/report.pdf"]
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'filename="datanuggets-report-r1-p1.pdf"' in r.headers["content-disposition"]
    assert r.content == base["pdf"] and r.content.startswith(b"%PDF-")
    for resp in got.values():
        assert_no_paths(resp.content.decode("latin-1"), base["data"])
    assert_no_paths(json.dumps(base["numbers"]), base["data"])


def test_report_json_is_the_box_plots_tabs_numbers(base):
    """The job read the run as GET /runs/r1/plot and /cells send it: report.json equals the
    numbers built from those payloads, and the plot's fields equal the job's own read, but for
    each file's events, which the plot route adds from the run's sources.json (cell-rows.md) and
    the report doesn't use."""
    P, X, body = base["plot"], base["cells"], base["numbers"]
    run = base["data"] / "ws" / "local" / "runs" / "r1"
    record = read_json(run / "run.json")
    data = worker.run_data(run, record, base["manifest"]["settings"])
    assert all(f["events"] == 50000 for f in P["files"])  # 202's events, in each upload
    for k, v in data.items():
        want = {x: P[k][x] for x in v} if k == "nuggets" else P[k]
        if k == "files":
            want = [{x: y for x, y in f.items() if x != "events"} for f in want]
        assert json.loads(json.dumps(v)) == want, k
    w = stats.cell_weights(P["nuggets"], X)
    cols = [stats.column(X["values"], j) for j in range(len(P["columns"]))]
    units = F.plot_units(P["transform"], list(range(len(P["columns"]))))
    assert body["units"] == units
    assert [(c["a"], c["b"]) for c in body["comparisons"]] == [([1, 3], [6]), ([5], "rest")]
    for c in body["comparisons"]:
        want = numbers.compare(P, X, cols, w, units, c["a"], c["b"])
        assert json.loads(json.dumps(want)) == c
    assert body["sampled"]["n"] == X["n"] and body["sampled"]["cells_per_file"] == 300


@pytest.mark.skipif(NODE is None, reason="node isn't installed")
def test_cluster_5_against_the_rest_equals_stats_js_on_the_runs_payloads(base, tmp_path):
    """End to end: the box plots tab's own code on the payloads the browser gets, against the
    PDF's numbers for cluster 5 and the rest, to the last bit, and the PDF prints them."""
    js = node_runner(tmp_path, {"stats": "features/cluster-panel/stats.js",
                                "num": "features/cluster-panel/numbers.js"})  # fmt: skip
    got = js(
        """
        const { P, X } = IN, w = stats.cellWeights(P, X);
        const B = P.columns.map((_, j) => stats.boxes(P, X, Float64Array.from(X.values, r => r[j]), 5, w));
        const n = stats.counts(P, 5);
        return { all: B.map(b => b.all), rest: B.map(b => b.rest), n: B[0].n, restN: B[0].restN,
                 rows: num.markerRows(P.columns, B), cells: n.cells, total: n.total };
        """,
        {"P": base["plot"], "X": base["cells"]},
    )
    cmp = base["numbers"]["comparisons"][1]
    same([m["a"] for m in cmp["markers"]], got["all"])
    same([m["b"] for m in cmp["markers"]], got["rest"])
    assert [m["row"][:3] + m["row"][4:6] for m in cmp["markers"]] == got["rows"]
    A, B = cmp["sides"]["a"], cmp["sides"]["b"]
    assert (A["sampled"], B["sampled"]) == (got["n"], got["restN"])
    same(
        [A["cells"], A["total"], B["cells"]],
        [got["cells"], got["total"], got["total"] - got["cells"]],
    )
    flat = re.sub(r"\s+", "", "".join(t for p in read(base["pdf"]) for t in p.texts))
    for m in cmp["markers"]:  # the PDF's row: the screen's, with each side's whiskers
        assert re.sub(r"\s+", "", "".join(m["row"])) in flat


def test_the_bar_moves_through_every_step_in_order(base):
    """The job's progress lines (docs/app/report.md): the run read, each comparison's numbers,
    each comparison laid out, each page drawn and the PDF written, in that order, never falling,
    each step ending at its REPORT_STEPS mark."""
    path = base["data"] / "ws" / "local" / "jobs" / f"{base['job']['id']}.progress"
    steps = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    stages = [s["stage"] for s in steps if s["stage"] in REPORT_STEPS]
    assert [k for i, k in enumerate(stages) if i == 0 or stages[i - 1] != k] == list(REPORT_STEPS)
    assert [s["message"] for s in steps if s["stage"] == "layout"] == [
        "Laid out comparison 1 of 2",
        "Laid out comparison 2 of 2",
    ]
    ps = [s["p"] for s in steps]
    assert ps == sorted(ps)
    for k, mark in REPORT_STEPS.items():
        assert [s["p"] for s in steps if s["stage"] == k][-1] == pytest.approx(mark, abs=1e-4)


def test_a_running_reports_progress_is_its_jobs(on_copy):
    """While a report's job runs, each route that shows the report gives the progress its worker
    last wrote, with no GET /jobs in between (contract section 3.8: progress is its job's). The
    job is held here as a worker holds it: marked running, with a line in its progress file."""
    c = on_copy(workers=0)
    r = post(c, [{"a": [2], "b": "rest"}])
    jid = r.json()["job"]["id"]
    job = next(j for j in c.app.state.dn.jobs.jobs.values() if j.record["id"] == jid)
    job.record["status"] = "running"
    line = {"p": 0.4756, "stage": "draw", "message": "Drew page 3 of 7", "t": 0.0}
    job.path(".progress").write_text(json.dumps(line) + "\n", encoding="utf-8")
    seen = [
        c.get(f"{REPORTS}/p2").json(),
        c.get(REPORTS).json()["reports"][-1],
        c.get(f"{API}/workspace").json()["reports"][-1],
    ]
    assert [(v["id"], v["status"], v["progress"]) for v in seen] == [("p2", "running", 0.4756)] * 3
    job.record["status"] = "queued"
    assert c.post(f"{API}/jobs/{jid}/cancel").status_code == 202


def test_refusals_name_their_field_and_start_no_job(on_copy):
    c = on_copy(report_comparisons_max=3)
    held = sorted(x["cluster"] for x in c.get(f"{API}/runs/r1").json()["clusters"])
    k = max(held)
    before = len(jobs(c))
    assert_error(post(c, rid="r9"), 404, "not_found")
    for u in ("/runs/r9/reports", "/runs/r1/reports/p9", "/runs/r1/reports/p9/report.pdf"):
        assert_error(c.get(API + u), 404, "not_found")
    assert_error(c.delete(f"{REPORTS}/p9"), 404, "not_found")
    schema = [
        ({"comparisons": TWO, "x": 1}, "x"),
        ({"comparisons": [{"a": ["1"], "b": "rest"}]}, "comparisons"),
        ({"comparisons": [{"a": [1.0], "b": "rest"}]}, "comparisons"),
        ({"comparisons": [{"a": [1], "b": "all"}]}, "comparisons"),
        ({"comparisons": [{"a": [1], "b": "rest", "c": [2]}]}, "comparisons"),
        ({"comparisons": [{"a": [1], "b": "rest"}] * 101}, "comparisons"),
        ({"comparisons": [{"a": list(range(1, 102)), "b": "rest"}]}, "comparisons"),
        ({"comparisons": TWO, "title": 5}, "title"),
        ({}, "comparisons"),
    ]
    for body, param in schema:
        assert_error(c.post(REPORTS, json=body), 422, "invalid_setting", param)
    checked = [
        ([], "Add at least one comparison."),
        ([{"a": [], "b": "rest"}], "Comparison 1: choose at least one cluster for A."),
        ([{"a": [2], "b": [2, 2]}], "Comparison 1: B names a cluster twice."),
        ([{"a": [99], "b": "rest"}], f"Comparison 1: cluster 99 is not in this run (clusters 1 to {k})."),
        ([{"a": [1], "b": [4, 1]}], "Comparison 1: a cluster cannot be on both sides."),
        ([{"a": held, "b": "rest"}], "Comparison 1: A holds every cluster, so the rest is empty."),
        ([{"a": [2, 1], "b": [3]}, {"a": [1, 2], "b": [3]}], "Comparison 2 repeats an earlier one."),
        (TWO + TWO[:1] + [{"a": [7], "b": "rest"}], "comparisons is 4; this server allows at most 3."),
    ]  # fmt: skip
    for comparisons, message in checked:
        err = assert_error(post(c, comparisons), 422, "invalid_setting", "comparisons")
        assert err["message"] == message
    for title, n in (("x" * 121, 121), ("é" * 121, 121)):
        err = assert_error(post(c, title=title), 422, "invalid_setting", "title")
        assert err["message"] == f"The title has {n} characters; at most 120."
    for title in ("two\nlines", "tab\there", "zero\u200bwidth", "private \ue000"):
        err = assert_error(post(c, title=title), 422, "invalid_setting", "title")
        assert err["message"] == "The title can hold letters, numbers, spaces and punctuation only."
    assert len(jobs(c)) == before
    assert (
        c.get(REPORTS).json()["reports"][0]["id"] == "p1"
        and len(c.get(REPORTS).json()["reports"]) == 1
    )


def test_a_run_that_is_not_done_or_holds_its_cap_takes_no_report(on_copy):
    c = on_copy(workers=0, reports_per_run=1)
    assert_error(post(c), 409, "wrong_state")  # r1 holds p1, the cap
    r = c.post(f"{API}/flow/runs", json=RUN)
    assert r.status_code == 202
    err = assert_error(post(c, rid="r2"), 409, "wrong_state")
    assert err["message"] == "Run r2 is not done."


def test_a_queued_report_holds_its_run_until_cancelled_and_leaves_nothing(on_copy):
    c = on_copy(workers=0)
    r = post(c, [{"a": [2], "b": "rest"}])
    assert r.status_code == 202, r.text
    rep, jid = r.json()["report"], r.json()["job"]["id"]
    assert rep["id"] == "p2" and rep["status"] == "queued"
    err = assert_error(c.delete(f"{REPORTS}/p2"), 409, "wrong_state")
    assert err["message"] == f"Report p2 is still being made; cancel job {jid} first."
    assert_error(c.delete(f"{API}/runs/r1"), 409, "wrong_state")
    assert_error(c.get(f"{REPORTS}/p2/report.pdf"), 409, "wrong_state")
    assert c.post(f"{API}/jobs/{jid}/cancel").status_code == 202
    assert wait_job(c, jid)["status"] == "cancelled"
    view = c.get(f"{REPORTS}/p2").json()
    assert view["status"] == "cancelled" and view["error"]["code"] == "cancelled"
    assert view["url"] is None and view["pages"] is None
    assert not (ws_dir(c) / "reports" / "p2").exists()
    assert_error(c.get(f"{REPORTS}/p2/report.pdf"), 409, "wrong_state")
    assert c.delete(f"{REPORTS}/p2").status_code == 204
    assert [x["id"] for x in c.get(REPORTS).json()["reports"]] == ["p1"]
    assert [x["id"] for x in c.get(f"{API}/workspace").json()["reports"]] == ["p1"]
    assert_error(c.get(f"{REPORTS}/p2"), 404, "not_found")


def test_deletes_remove_the_folder_and_a_runs_delete_takes_its_reports(on_copy):
    c = on_copy()
    folder = ws_dir(c) / "reports"
    assert c.delete(f"{REPORTS}/p1").status_code == 204
    assert not (folder / "p1").exists()
    assert_error(c.delete(f"{REPORTS}/p1"), 404, "not_found")
    r = post(c)
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done"
    assert (folder / "p2" / REPORT_PDF).is_file()
    assert c.delete(f"{API}/runs/r1").status_code == 204
    assert not (folder / "p2").exists()
    assert c.get(f"{API}/workspace").json()["reports"] == []
    assert_error(c.get(REPORTS), 404, "not_found")


def test_the_boot_removes_what_a_stop_cut_off(base, tmp_path):
    """A report queued when the server stopped fails at the next boot, which removes its folder
    and any folder with no report, and keeps the done report's."""
    settings = make_settings(tmp_path, workers=0)
    shutil.copytree(base["data"], settings.data_dir)
    reports = settings.data_dir / "ws" / "local" / "reports"
    with new_client(settings) as c:
        assert post(c).status_code == 202
        (reports / "p2").mkdir()
        (reports / "p2" / (REPORT_PDF + ".part")).write_bytes(b"%PDF-1.4 cut off")
        (reports / "p9").mkdir()
    with new_client(make_settings(tmp_path, workers=1)) as c:
        view = c.get(f"{REPORTS}/p2").json()
        assert view["status"] == "failed"
        assert sorted(p.name for p in reports.iterdir()) == ["p1"]
        assert c.get(f"{REPORTS}/p1/report.pdf").content == base["pdf"]


def test_a_gate_deleted_before_the_report_is_named_on_the_cover(base, on_copy):
    c = on_copy()
    assert c.delete(f"{API}/flow/gates/g1").status_code == 204
    r = post(c, [{"a": [5], "b": "rest"}])
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done", c.get(f"{API}/jobs").text
    body = json.loads((ws_dir(c) / "reports" / "p2" / REPORT_NUMBERS).read_text(encoding="utf-8"))
    line = "g1 (deleted before this report; its settings were not kept)"
    assert body["cover"]["gate"] == [["Gate", line]]
    assert {row[3] for row in body["cover"]["files"]["rows"]} == {F.NONE}  # no events kept
    pdf = c.get(f"{REPORTS}/p2/report.pdf").content
    assert line in [t for p in read(pdf) for t in p.texts]
    assert body["comparisons"] == base["numbers"]["comparisons"][1:]  # the run's own numbers


def test_the_cover_names_a_left_out_channel_by_its_stain(base, on_copy):
    """The report's spec holds the gate's channels, so a channel the run left out, which the
    run's record does not name, reads on the cover as the app names it: its stain, then its
    $PnN. A row filter on a clustered channel reads the same way, from the run's labels."""
    rec = base["manifest"]["record"]
    (gone, kept), (gone_label, kept_label) = rec["channels"][:2], rec["labels"][:2]
    assert gone_label == f"{gone_label.split(' (')[0]} ({gone})" and kept_label != kept  # stained
    c = on_copy()
    low = -1_000_000  # keeps every cell
    flt = {"column": kept, "op": ">", "value": low}
    r = c.post(f"{API}/flow/runs", json=RUN | {"exclude_channels": [gone], "row_filters": [flt]})
    assert r.status_code == 202, r.text
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done", c.get(f"{API}/jobs").text
    r = post(c, [{"a": [1], "b": "rest"}], rid="r2")
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done", c.get(f"{API}/jobs").text
    body = json.loads((ws_dir(c) / "reports" / "p2" / REPORT_NUMBERS).read_text(encoding="utf-8"))
    named = dict(body["cover"]["settings"])
    assert named["Channels left out"] == gone_label
    assert named["Row filters"] == f"{kept_label} > {F.fmt_num(low)}"
    pdf = c.get(f"{API}/runs/r2/reports/p2/report.pdf").content
    flat = "".join(t for p in read(pdf) for t in p.texts).replace(" ", "")
    assert gone_label.replace(" ", "") in flat


def test_a_run_with_no_sampled_cells_reports_counts_without_boxes(on_copy):
    c = on_copy()
    r = c.post(f"{API}/flow/runs", json=RUN | {"cells_per_file": 0})
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done"
    r = post(c, [{"a": [1], "b": "rest"}], rid="r2")
    assert wait_job(c, r.json()["job"]["id"])["status"] == "done", c.get(f"{API}/jobs").text
    body = json.loads((ws_dir(c) / "reports" / "p2" / REPORT_NUMBERS).read_text(encoding="utf-8"))
    cmp = body["comparisons"][0]
    assert cmp["markers"] == [] and cmp["notes"] == [numbers.NO_CELLS]
    assert cmp["sides"]["a"]["sampled"] is None and "sampled" not in cmp["sides"]["a"]["line"]
    assert body["sampled"]["n"] is None
    assert dict(body["cover"]["run"])["Sampled cells"].startswith("none: this run sampled no cells")
    pages = read(c.get(f"{API}/runs/r2/reports/p2/report.pdf").content)
    assert numbers.NO_CELLS in [t for p in pages for t in p.texts]
    assert not any(t.startswith("Markers") for p in pages for t in p.texts)
