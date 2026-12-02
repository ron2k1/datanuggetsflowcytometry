"""The report builder's words and checks, app/web/features/report/sides.js, run in Node: the side
names and live counts on the public PBMC run r3, the one-click list, the request body, and every
fault the builder marks, which must be the message POST /runs/{rid}/reports answers for the same
comparisons (features/report/router.py runs on the same inputs here). Also the constants the web
mirrors from the server. Skips without Node."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from dnapp.core.config import BOX_MIN_CELLS, LOCAL_CAPS, REPORT_TITLE_MAX, TRIAL_CAPS
from dnapp.core.errors import ApiError
from dnapp.features.report import numbers, stats
from dnapp.features.report.router import checked_comparisons, checked_title
from dnapp.features.report.schemas import ReportRequest
from webjs import NODE, fixture, node_runner

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
KS = list(range(1, 9))  # r3's clusters


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_runner(
        tmp_path_factory.mktemp("web"),
        {"sides": "features/report/sides.js", "config": "shared/config.js"},
    )


@pytest.fixture(scope="module")
def P3():
    return fixture("GET__runs__r3__plot.json")


def test_side_names_and_titles(js):
    got = js(
        "return [sides.sideName([3]), sides.sideName([2, 4]), sides.sideName('rest'), "
        "sides.sideName('rest', true), sides.titleOf([2, 4], [7]), sides.titleOf([5], 'rest')];"
    )
    assert got == [
        "Cluster 3", "Clusters 2+4", "the rest of the run", "Rest of the run",
        "Clusters 2+4 vs Cluster 7", "Cluster 5 vs the rest of the run",
    ]  # fmt: skip
    assert [numbers.side_name(s) for s in ([3], [2, 4], "rest")] == got[:3]
    assert numbers.title_of([2, 4], [7]) == got[4]


def test_the_live_counts_on_r3_are_exact_and_equal_the_servers(js, P3):
    sides_ = [([2, 4], [2, 4]), ("rest", [2, 4]), ([3], [3]), ([1], [1]), ("rest", [5])]
    got = js(
        "return IN.list.map(([s, a]) => sides.sideLabel(IN.P, s, a));",
        {"P": P3, "list": sides_},
    )
    files = [f["number"] for f in P3["files"]]
    want = []
    for s, a in sides_:
        n = stats.side_counts(P3["nuggets"], numbers.members(s, a), files)
        want.append(numbers.side_label(s, n["cells"], n["total"]))
    assert got == want
    # r3's real numbers: exact cells (sums of nugget weights), never a sampled count
    assert got[0] == "Clusters 2+4: 14,273 cells, 13.3%"
    assert got[1] == "Rest of the run: 93,308 cells, 86.7%"
    assert got[2] == "Cluster 3: 17,484 cells, 16.3%"


def test_each_cluster_against_the_rest_and_the_request_body(js):
    got = js(
        "return [sides.addEachVsRest([], [1, 2, 3]), sides.clusterVsRest(5), "
        "sides.requestOf('  Spleen  ', [{ a: [4, 2], b: [9, 7] }, { a: [3], b: 'rest' }]), "
        "sides.requestOf('   ', [{ a: [1], b: 'rest' }])];"
    )
    assert got[0] == [{"a": [1], "b": "rest"}, {"a": [2], "b": "rest"}, {"a": [3], "b": "rest"}]
    assert got[1] == {"a": [5], "b": "rest"}
    assert got[2] == {
        "title": "Spleen",
        "comparisons": [{"a": [2, 4], "b": [7, 9]}, {"a": [3], "b": "rest"}],
    }
    assert got[3] == {"title": None, "comparisons": [{"a": [1], "b": "rest"}]}
    for body in got[2:]:  # the server's schema takes what the builder sends
        ReportRequest.model_validate(body)


def test_each_cluster_against_the_rest_keeps_the_comparisons_built_by_hand(js):
    """addEachVsRest gives every cluster against the rest, in cluster order, then each other
    comparison the list held, in its order: a card built by hand stays, one per cluster against
    the rest is never repeated, and a blank card (no cluster on either side) goes."""
    built = [{"a": [1], "b": [3]}, {"a": [3], "b": "rest"}, {"a": [], "b": "rest"},
             {"a": [], "b": []}, {"a": [2, 4], "b": [7]}, {"a": [5, 6], "b": "rest"}]  # fmt: skip
    got = js(
        "return [sides.addEachVsRest(IN, [1, 2, 3, 4]), sides.addEachVsRest([], [2, 5])];", built
    )
    assert got[0] == [
        {"a": [1], "b": "rest"}, {"a": [2], "b": "rest"}, {"a": [3], "b": "rest"},
        {"a": [4], "b": "rest"}, {"a": [1], "b": [3]}, {"a": [2, 4], "b": [7]},
        {"a": [5, 6], "b": "rest"},
    ]  # fmt: skip
    assert got[1] == [{"a": [2], "b": "rest"}, {"a": [5], "b": "rest"}]


def test_an_untitled_report_has_the_name_its_pdf_has(js):
    got = js("return [sides.reportTitle('r2', null), sides.reportTitle('r2', 'Spleen, day 3')];")
    assert got == [numbers.default_title("r2"), "Spleen, day 3"]
    assert got[0] == "Run r2: cluster report"


def _server(comparisons, cap):
    """The router's message for comparisons on a run of clusters KS under cap, or None."""
    s = SimpleNamespace(settings=SimpleNamespace(caps=SimpleNamespace(report_comparisons_max=cap)))
    try:
        checked_comparisons(ReportRequest.model_validate({"comparisons": comparisons}), s, set(KS))
    except ApiError as e:
        return e.message
    return None


FAULTY = [
    [{"a": [], "b": "rest"}],
    [{"a": [1], "b": []}],
    [{"a": [1, 1], "b": "rest"}],
    [{"a": [1], "b": [2, 2]}],
    [{"a": [99], "b": "rest"}],
    [{"a": [1], "b": [12, 10]}],
    [{"a": [4, 2], "b": [7, 4]}],
    [{"a": KS, "b": "rest"}],
    [{"a": [3], "b": "rest"}, {"a": [1], "b": [2]}, {"a": [3], "b": "rest"}],
    [{"a": [2, 1], "b": [3]}, {"a": [1, 2], "b": [3]}],
    [],
    [{"a": [c], "b": "rest"} for c in KS] + [{"a": [1], "b": [c]} for c in KS[1:]],
]


def test_every_fault_is_the_servers_message(js):
    """The builder's first fault in a list, in the order the server checks, is the message the
    server answers; a list the builder passes, the server takes."""
    cap = 12
    got = js(
        """
        return IN.lists.map(list => {
          const f = sides.faults(list, IN.ks, IN.cap);
          return f.whole && (list.length === 0 || list.length > IN.cap) ? f.whole : f.each.find(Boolean) || null;
        });
        """,
        {"lists": FAULTY, "ks": KS, "cap": cap},
    )
    want = [_server(c, cap) for c in FAULTY]
    assert all(want), want
    assert got == want
    good = [{"a": [2, 4], "b": [7]}, {"a": [5], "b": "rest"}, {"a": [1], "b": [3]}]
    assert js("return sides.faults(IN, [1,2,3,4,5,6,7,8], 24);", good) == {
        "each": [None] * 3,
        "whole": None,
    }
    assert _server(good, 24) is None


def test_the_title_checks_are_the_servers(js):
    titles = ["Spleen, day 3", "x" * REPORT_TITLE_MAX, "x" * (REPORT_TITLE_MAX + 1),
              "two\nlines", "tab\there", "zero\u200bwidth", "private \ue000", "  ", "émigré · ↑"]  # fmt: skip
    got = js("return IN.map(t => [sides.titleFault(t), sides.sentTitle(t)]);", titles)
    for t, (fault, sent) in zip(titles, got):
        try:
            kept, msg = checked_title(t), None
        except ApiError as e:
            kept, msg = None, e.message
        assert fault == msg, t
        if msg is None:
            assert sent == kept, t


def test_the_web_mirrors_the_servers_constants(js):
    got = js(
        "return [config.REPORT_TITLE_MAX, config.BOX_MIN_CELLS, config.REPORT_COMPARISONS_FALLBACK];"
    )
    assert got == [REPORT_TITLE_MAX, BOX_MIN_CELLS, TRIAL_CAPS.report_comparisons_max]


def test_the_comparisons_cap_is_lower_in_trial():
    assert TRIAL_CAPS.report_comparisons_max == 24
    assert TRIAL_CAPS.report_comparisons_max < LOCAL_CAPS.report_comparisons_max
    assert LOCAL_CAPS.report_comparisons_max >= LOCAL_CAPS.k_max  # each cluster vs the rest fits
    assert TRIAL_CAPS.reports_per_run == 20
    assert LOCAL_CAPS.reports_per_run is None
