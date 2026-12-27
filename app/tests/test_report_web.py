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
    new = lambda k: {"a": [k], "b": "rest", "mode": "both"}
    assert got[0] == [new(1), new(2), new(3)]
    assert got[1] == new(5)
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
    new = lambda k: {"a": [k], "b": "rest", "mode": "both"}
    # the held card for cluster 3 stays as it was built; the added ones start on Both
    assert got[0] == [
        new(1), new(2), {"a": [3], "b": "rest"}, new(4), {"a": [1], "b": [3]},
        {"a": [2, 4], "b": [7]}, {"a": [5, 6], "b": "rest"},
    ]  # fmt: skip
    assert got[1] == [new(2), new(5)]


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


def test_separately_expands_into_one_comparison_per_cluster(js):
    """A Separately card (mode "separately") with more than one A cluster is one comparison per A cluster, in
    cluster order, against the same B; any other card is one comparison as it is. The request
    sends the expanded list, with no card number, and the server takes it."""
    built = [{"a": [4, 1, 3], "b": "rest", "mode": "separately"}, {"a": [2], "b": [5], "mode": "separately"},
             {"a": [6, 7], "b": [8]}]  # fmt: skip
    got = js("return [sides.expand(IN), sides.requestOf('', IN)];", built)
    assert got[0] == [
        {"a": [1], "b": "rest", "card": 0}, {"a": [3], "b": "rest", "card": 0},
        {"a": [4], "b": "rest", "card": 0}, {"a": [2], "b": [5], "card": 1},
        {"a": [6, 7], "b": [8], "card": 2},
    ]  # fmt: skip
    sent = got[1]["comparisons"]
    assert sent == [{k: v for k, v in e.items() if k != "card"} for e in got[0]]
    ReportRequest.model_validate(got[1])
    assert _server(sent, 24) is None


def test_separately_with_every_cluster_against_the_rest_is_valid(js):
    """Separately with A every cluster and B the rest is each cluster against the others, so the
    rest is never empty; Grouped, the same card leaves the rest empty, as the server says."""
    got = js(
        "return [sides.faults([{ a: IN, b: 'rest', mode: 'separately' }], IN, 24),"
        " sides.faults([{ a: IN, b: 'rest' }], IN, 24),"
        " sides.requestOf('', [{ a: IN, b: 'rest', mode: 'separately' }]).comparisons];",
        KS,
    )
    assert got[0] == {"each": [None], "whole": None}
    empty = "Comparison 1: A holds every cluster, so the rest is empty."
    assert got[1] == {"each": [empty], "whole": None}
    assert got[2] == [{"a": [c], "b": "rest"} for c in KS]
    assert _server(got[2], 24) is None
    assert _server([{"a": KS, "b": "rest"}], 24) == empty


def test_the_cap_and_repeats_count_expanded_comparisons(js):
    """The cap counts the comparisons sent, not the cards, and a repeat is numbered by its place
    among them: cluster 2 against the rest is comparison 2 of the Separately card, so the card
    after it is comparison 9 and repeats it."""
    built = [{"a": KS, "b": "rest", "mode": "separately"}, {"a": [2], "b": "rest"}]
    got = js(
        "return [sides.faults(IN, [1,2,3,4,5,6,7,8], 9), sides.faults(IN, [1,2,3,4,5,6,7,8], 8),"
        " sides.requestOf('', IN).comparisons];",
        built,
    )
    repeat = "Comparison 9 repeats an earlier one."
    assert got[0] == {"each": [None, repeat], "whole": None}
    assert got[1]["whole"] == "comparisons is 9; this server allows at most 8."
    assert _server(got[2], 9) == repeat
    assert _server(got[2], 8) == got[1]["whole"]


def test_separately_faults_are_the_servers_words_on_the_expanded_list(js):
    """Each card shows the first fault of its comparisons, numbered among all the comparisons
    sent: the message the server answers for the expanded request."""
    lists = [
        [{"a": [1, 99], "b": "rest", "mode": "separately"}],
        [{"a": [3], "b": [4]}, {"a": [1, 2], "b": [2], "mode": "separately"}],
        [{"a": [1, 2], "b": [], "mode": "separately"}],
        [{"a": [3, 1], "b": [5], "mode": "separately"}, {"a": [3], "b": [5]}],
        [{"a": [], "b": "rest", "mode": "separately"}],
    ]
    got = js(
        """
        return IN.map(list => {
          const f = sides.faults(list, [1,2,3,4,5,6,7,8], 24);
          return [f.each, sides.requestOf('', list).comparisons];
        });
        """,
        lists,
    )
    each = [g[0] for g in got]
    assert each == [
        ["Comparison 2: cluster 99 is not in this run (clusters 1 to 8)."],
        [None, "Comparison 3: a cluster cannot be on both sides."],
        ["Comparison 1: choose at least one cluster for B."],
        [None, "Comparison 3 repeats an earlier one."],
        ["Comparison 1: choose at least one cluster for A."],
    ]
    for card_faults, (_, sent) in zip(each, got):
        assert _server(sent, 24) == next(f for f in card_faults if f)


def test_every_comparison_a_card_makes_has_its_own_fault(js):
    """expandedFaults gives each comparison's fault as sent, in order, so a Separately card whose
    comparisons both repeat earlier ones has two; the card shows the first, as the server names
    it. The builder counts these for 'N comparisons need a fix'."""
    built = [{"a": [1], "b": "rest"}, {"a": [2], "b": "rest"},
             {"a": [2, 1], "b": "rest", "mode": "separately"}]  # fmt: skip
    got = js(
        "return [sides.expandedFaults(IN, [1,2,3,4,5,6,7,8]), sides.faults(IN, [1,2,3,4,5,6,7,8], 24),"
        " sides.requestOf('', IN).comparisons];",
        built,
    )
    repeat = "Comparison 3 repeats an earlier one."
    assert got[0] == [None, None, repeat, "Comparison 4 repeats an earlier one."]
    assert got[1] == {"each": [None, None, repeat], "whole": None}
    assert _server(got[2], 24) == repeat


def test_a_cards_title_names_the_comparisons_it_makes(js):
    """Grouped, or one A cluster: 'Comparison i: A vs B', as the legend reads; Separately with
    more than one A cluster: the comparisons it makes, numbered among all of them."""
    got = js(
        "return [sides.cardTitle({ a: [3, 1, 2], b: 'rest', mode: 'separately' }, 4),"
        " sides.cardTitle({ a: [7, 2], b: [5], mode: 'separately' }, 1),"
        " sides.cardTitle({ a: [4, 2], b: [7] }, 2), sides.cardTitle({ a: [6], b: 'rest', mode: 'separately' }, 9),"
        " sides.cardTitle({ a: [], b: 'rest' }, 3), sides.cardTitle({ a: [1, 2], b: [], mode: 'separately' }, 5)];"
    )
    assert got == [
        "Comparisons 4 to 6: clusters 1, 2, 3, each vs the rest of the run",
        "Comparisons 1 to 2: clusters 2, 7, each vs Cluster 5",
        "Comparison 2: Clusters 2+4 vs Cluster 7",
        "Comparison 9: Cluster 6 vs the rest of the run",
        "Comparison 3",
        "Comparisons 5 to 6",
    ]


def test_each_vs_the_rest_skips_clusters_a_separately_card_holds(js):
    """Each cluster vs the rest adds no comparison a Separately card against the rest already
    makes, so the list it gives has no repeat; a Grouped card of several clusters holds none of
    them on its own."""
    got = js(
        "const l = sides.addEachVsRest(IN, [1, 2, 3]);"
        " return [l, sides.faults(l, [1, 2, 3], 24),"
        " sides.addEachVsRest([{ a: [1, 2], b: 'rest' }], [1, 2, 3]),"
        " sides.addEachVsRest([{ a: [1, 2, 3], b: 'rest', mode: 'separately' }], [1, 2, 3])];",
        [{"a": [1, 2], "b": "rest", "mode": "separately"}],
    )
    new = lambda k: {"a": [k], "b": "rest", "mode": "both"}
    assert got[0] == [new(3), {"a": [1, 2], "b": "rest", "mode": "separately"}]
    assert got[1] == {"each": [None, None], "whole": None}
    assert got[2] == [new(1), new(2), new(3), {"a": [1, 2], "b": "rest"}]
    # every cluster Separately against the rest: nothing to add
    assert got[3] == [{"a": [1, 2, 3], "b": "rest", "mode": "separately"}]


def test_both_makes_each_cluster_then_the_pooled_one(js):
    """Both, with more than one A cluster, is one comparison per A cluster, in cluster order, then
    the pooled one, all against the same B: clusters 3 and 1 against the rest are 1 vs the rest,
    3 vs the rest, then 1+3 vs the rest. One A cluster is one comparison. The request sends them
    so, with no card number, and the server takes it."""
    built = [{"a": [3, 1], "b": "rest", "mode": "both"}, {"a": [2], "b": "rest", "mode": "both"},
             {"a": [7, 5], "b": [8], "mode": "both"}]  # fmt: skip
    got = js(
        "return [sides.expand(IN), sides.requestOf('', IN), sides.faults(IN, [1,2,3,4,5,6,7,8], 24)];",
        built,
    )
    assert got[0] == [
        {"a": [1], "b": "rest", "card": 0}, {"a": [3], "b": "rest", "card": 0},
        {"a": [3, 1], "b": "rest", "card": 0}, {"a": [2], "b": "rest", "card": 1},
        {"a": [5], "b": [8], "card": 2}, {"a": [7], "b": [8], "card": 2},
        {"a": [7, 5], "b": [8], "card": 2},
    ]  # fmt: skip
    sent = got[1]["comparisons"]
    assert sent == [
        {"a": [1], "b": "rest"}, {"a": [3], "b": "rest"}, {"a": [1, 3], "b": "rest"},
        {"a": [2], "b": "rest"}, {"a": [5], "b": [8]}, {"a": [7], "b": [8]}, {"a": [5, 7], "b": [8]},
    ]  # fmt: skip
    assert got[2] == {"each": [None, None, None], "whole": None}
    ReportRequest.model_validate(got[1])
    assert _server(sent, 24) is None
    assert _server(sent, 6) == "comparisons is 7; this server allows at most 6."


def test_a_card_is_grouped_unless_it_says_otherwise_and_new_ones_start_on_both(js):
    """A card without a mode, or with one the builder doesn't know, is Grouped; the cards the
    builder makes (Add comparison, the box plots tab's cluster, Each cluster vs the rest) start on
    Both."""
    got = js(
        "return [sides.MODES, sides.modeOf({ a: [1, 2], b: 'rest' }),"
        " sides.modeOf({ a: [1, 2], b: 'rest', mode: 'pooled' }), sides.newCard(),"
        " sides.clusterVsRest(4), sides.expand([{ a: [2, 1], b: 'rest', mode: 'pooled' }])];"
    )
    assert got == [
        ["grouped", "separately", "both"], "grouped", "grouped",
        {"a": [], "b": "rest", "mode": "both"}, {"a": [4], "b": "rest", "mode": "both"},
        [{"a": [2, 1], "b": "rest", "card": 0}],
    ]  # fmt: skip


def test_both_with_every_cluster_against_the_rest_faults_on_the_pooled_one(js):
    """Both with A every cluster and B the rest: each cluster against the others is fine, but
    the pooled comparison leaves the rest empty, so the card shows that fault, numbered as the
    last of its comparisons, as the server says; Separately is the way to send it."""
    got = js(
        "const c = [{ a: IN, b: 'rest', mode: 'both' }];"
        " return [sides.faults(c, IN, 24), sides.expandedFaults(c, IN), sides.requestOf('', c).comparisons];",
        KS,
    )
    empty = "Comparison 9: A holds every cluster, so the rest is empty."
    assert got[0] == {"each": [empty], "whole": None}
    assert got[1] == [None] * 8 + [empty]
    assert _server(got[2], 24) == empty


def test_a_both_cards_title_names_each_then_together(js):
    """Both with more than one A cluster names each, then together, numbered among all the
    comparisons; one A cluster is a plain comparison; a side still empty leaves the name only."""
    got = js(
        "return [sides.cardTitle({ a: [27, 16], b: 'rest', mode: 'both' }, 1),"
        " sides.cardTitle({ a: [7, 2], b: [5], mode: 'both' }, 4),"
        " sides.cardTitle({ a: [6], b: 'rest', mode: 'both' }, 9),"
        " sides.cardTitle({ a: [1, 2], b: [], mode: 'both' }, 5),"
        " sides.cardName({ a: [1, 2, 3], b: 'rest', mode: 'both' }, 2)];"
    )
    assert got == [
        "Comparisons 1 to 3: clusters 16, 27, each, then together, vs the rest of the run",
        "Comparisons 4 to 6: clusters 2, 7, each, then together, vs Cluster 5",
        "Comparison 9: Cluster 6 vs the rest of the run",
        "Comparisons 5 to 7",
        "Comparisons 2 to 5",
    ]


def test_each_vs_the_rest_skips_clusters_a_both_card_holds(js):
    """Each cluster vs the rest adds no comparison a Both card against the rest already makes;
    the Both card's pooled comparison is not a repeat of any of them."""
    got = js(
        "const l = sides.addEachVsRest(IN, [1, 2, 3]);"
        " return [l, sides.faults(l, [1, 2, 3], 24), sides.requestOf('', l).comparisons];",
        [{"a": [2, 1], "b": "rest", "mode": "both"}],
    )
    assert got[0] == [
        {"a": [3], "b": "rest", "mode": "both"},
        {"a": [2, 1], "b": "rest", "mode": "both"},
    ]
    assert got[1] == {"each": [None, None], "whole": None}
    assert got[2] == [{"a": [3], "b": "rest"}, {"a": [1], "b": "rest"}, {"a": [2], "b": "rest"},
                      {"a": [1, 2], "b": "rest"}]  # fmt: skip
    assert _server(got[2], 24) is None


def test_repeat_cards_marks_the_cards_whose_fault_is_a_repeat(js):
    """repeatCards says, per card, whether the fault the card shows is a repeat: true for a later
    card that a Both card's own comparison repeats, false for a card with no fault or with a fault
    of its own, even when one of its later comparisons repeats."""
    lists = [
        [{"a": [1, 2], "b": "rest", "mode": "both"}, {"a": [2], "b": "rest", "mode": "both"}],
        [{"a": [1], "b": "rest"}, {"a": [0, 1], "b": "rest", "mode": "both"}],
        [{"a": [3], "b": "rest"}, {"a": [3, 4], "b": "rest", "mode": "separately"}],
        [{"a": [], "b": "rest"}, {"a": [5], "b": [6]}],
    ]
    got = js(
        "return IN.map(l => [sides.repeatCards(l, [1,2,3,4,5,6,7,8]),"
        " sides.faults(l, [1,2,3,4,5,6,7,8], 24).each]);",
        lists,
    )
    assert got == [
        [[False, True], [None, "Comparison 4 repeats an earlier one."]],
        [[False, False], [None, "Comparison 2: cluster 0 is not in this run (clusters 1 to 8)."]],
        [[False, True], [None, "Comparison 2 repeats an earlier one."]],
        [[False, False], ["Comparison 1: choose at least one cluster for A.", None]],
    ]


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
