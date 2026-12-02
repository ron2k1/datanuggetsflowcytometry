"""The Live cells step's row logic, app/web/features/live-cells/rows.js, run in Node: the channels
its dropdowns offer, the rows it starts with and adds, and the filters it hands on. The channel
list is the PBMC demo's, from the step's GET fixture. The module and the shared ones it imports
are copied beside a package.json that marks them as ES modules, so any Node from 18 on runs them;
the tests skip where Node isn't installed."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
MODULES = ("shared/config.js", "shared/channels.js", "features/live-cells/rows.js")
pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
# the PBMC demo's forward and side scatter, in the file's order
SCATTER = ["FSC-A", "FSC-H", "SSC-A", "SSC-B-A", "SSC-B-H", "SSC-H"]


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    """js(body) runs body as a function in Node with `rows` (rows.js) and `config` (config.js)
    imported, and returns what it returns, through JSON."""
    root = tmp_path_factory.mktemp("web")
    for rel in MODULES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(WEB / rel, root / rel)
    (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    script = root / "run.js"

    def run(body: str):
        script.write_text(
            "import * as rows from './features/live-cells/rows.js';\n"
            "import * as config from './shared/config.js';\n"
            f"const out = (() => {{ {body} }})();\n"
            "process.stdout.write(JSON.stringify(out === undefined ? null : out));\n",
            encoding="utf-8",
        )
        done = subprocess.run(
            [NODE, str(script)], capture_output=True, text=True, timeout=60, check=False
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@pytest.fixture(scope="module")
def step():
    """The step's GET fixture: the PBMC demo's file 1 channels and the package's suggestion."""
    path = WEB / "fixtures" / "GET__flow__gates__g1__livecells.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_dropdowns_offer_marker_channels_only(js, step):
    """The file's channels in its order, but not forward or side scatter and not Time: those are
    no dye or protein. Scatter is the package's (FLOW_SCATTER_PATTERNS, through channels.js
    isScatter), so a Navios's FS INT and a lowercase ssc-a are scatter and an SSEA4 marker, a
    channel named FS1 or a mass cytometer's isotopes are not."""
    channels = step["channels"]
    got = js(f"return rows.filterChannels({json.dumps(channels)}).map(c => c.pnn);")
    pnn = [c["pnn"] for c in channels]
    assert [c for c in pnn if c not in got] == [*SCATTER, "Time"]
    assert got == [c for c in pnn if c not in SCATTER and c != "Time"] and len(got) == 32
    names = [
        "FSC-A",
        "SSC-W",
        "SSC-B-H",
        "FS INT",
        "ssc-a",
        "SS",
        "TIME",
        "time",
        "HDR-T",
        "Time (s)",
        "FJComp-PerCP-A",
        "Zombie NIR-A",
        "CD3-FSC",
        "Timestamp",
        "SSEA4-A",
        "FS1-A",
        "Ce140Di",
    ]
    got = js(f"return {json.dumps(names)}.map(rows.canFilter);")
    assert got == [False] * 10 + [True] * 7
    # the same answer as the package's own scatter and time rules, name by name
    from datanuggets_flow._defaults import FLOW_TIME_PATTERN
    from datanuggets_flow._pipeline.clustering import SCATTER as PACKAGE_SCATTER

    time = re.compile(FLOW_TIME_PATTERN, re.IGNORECASE | re.ASCII)
    assert got == [not (time.match(n) or any(s.match(n) for s in PACKAGE_SCATTER)) for n in names]


def test_a_file_of_scatter_and_time_offers_nothing(js):
    """With no marker channel there is nothing to offer: the step shows a note, not a dropdown."""
    only = [{"pnn": n, "pns": ""} for n in ("FSC-A", "FSC-H", "SSC-A", "SSC-H", "Time")]
    assert js(f"return rows.filterChannels({json.dumps(only)});") == []


def test_the_first_rows_are_the_two_roles_on_the_suggestion(js, step):
    got = js(f"return rows.startRows({json.dumps(step['suggested'])});")
    assert got == [
        {"role": "viability", "channel": "FJComp-LIVE DEAD Blue-A", "keep": "<"},
        {"role": "cd45", "channel": "FJComp-PerCP-A", "keep": ">"},
    ]
    # a suggestion that is the time channel, scatter or none leaves its row on None
    odd = {"viability": "Time", "cd45": None, "candidates": {"viability": [], "cd45": []}}
    got = js(f"return rows.startRows({json.dumps(odd)}).map(r => r.channel);")
    assert got == [None, None]
    odd |= {"viability": "SSC-A", "cd45": "FS INT"}
    got = js(f"return rows.startRows({json.dumps(odd)}).map(r => r.channel);")
    assert got == [None, None]


def test_rows_add_up_to_the_channels_and_only_added_ones_go(js, step):
    """Added rows start on None, keeping above; as many rows as channels offered, fewer under a
    server's cap; the two role rows stay. Added rows on None are numbered among the added rows,
    from 1."""
    sug, ch = json.dumps(step["suggested"]), json.dumps(step["channels"])
    got = js(
        f"const ch = {ch}, name = list => list.map((x, i) => rows.rowName(x, i, list, ch));"
        f"let r = rows.startRows({sug}); r = rows.addRow(rows.addRow(r));"
        "const kept = rows.removeRow(r, 2), roleKept = rows.removeRow(r, 0);"
        "return {r, kept, roleKept, names: name(r), keptNames: name(kept),"
        " max: [rows.maxRows(32, null), rows.maxRows(32, 8), rows.maxRows(3, 8),"
        " rows.maxRows(0, null)]};"
    )
    added = {"role": None, "channel": None, "keep": ">"}
    assert got["r"][2:] == [added, added] and len(got["r"]) == 4
    assert got["kept"] == got["r"][:2] + [added]
    assert got["roleKept"] == got["r"]  # a role row is set to None, never removed
    # the role rows sit on the suggestion, so they read as its markers: the dye's $PnS is DEAD
    assert got["names"] == ["DEAD", "CD45", "Channel 1", "Channel 2"]
    assert got["keptNames"] == ["DEAD", "CD45", "Channel 1"]
    assert got["max"] == [32, 8, 3, 0]


def test_a_row_is_named_after_the_marker_it_filters(js, step):
    """A row on a channel reads as that channel's marker, its $PnS, else its $PnN: the CD45 row
    switched to the Alexa Fluor 647 channel reads IgG, not CD45. A role row on None keeps its role
    as the hint; an added row on None is Channel n, counted among the added rows by place, so a
    pick never renumbers them."""
    channels = step["channels"] + [{"pnn": "FL1-H", "pns": ""}, {"pnn": "FL2-H", "pns": "  "}]
    r = [
        {"role": "viability", "channel": None, "keep": "<"},
        {"role": "cd45", "channel": "FJComp-Alexa Fluor 647-A", "keep": ">"},
        {"role": None, "channel": "FJComp-BV510-A", "keep": ">"},
        {"role": None, "channel": None, "keep": ">"},
        {"role": None, "channel": "FL1-H", "keep": ">"},
        {"role": None, "channel": "FL2-H", "keep": ">"},
        {"role": None, "channel": "Not in the file", "keep": ">"},
    ]
    got = js(
        f"const ch = {json.dumps(channels)}, r = {json.dumps(r)};"
        "return {names: r.map((x, i) => rows.rowName(x, i, r, ch)),"
        " none: rows.rowName({role: 'cd45', channel: null, keep: '>'}, 1, r, ch),"
        " markers: ['FJComp-PerCP-A', 'FL1-H', 'FL2-H', 'SSC-A', 'Other'].map(p => rows.markerName(ch, p))};"
    )
    assert got["names"] == ["Viability dye", "IgG", "CD3", "Channel 2", "FL1-H", "FL2-H", "Not in the file"]  # fmt: skip
    assert got["none"] == "CD45"
    assert got["markers"] == ["CD45", "FL1-H", "FL2-H", "SSC-A", "Other"]


def test_row_names_never_repeat(js, step):
    """Two rows never share a name, so each row's label, Remove button and line input stay apart
    for assistive technology. A channel whose marker another channel of the file carries too, as
    the -A and -H of one stain can, reads in full, "$PnS ($PnN)", whatever the other rows hold. So
    does a channel whose marker is another row's name: the CD45 channel in an added row while the
    CD45 row is on None, or a $PnS that reads like an added row's "Channel n"."""
    dup = [
        {"pnn": "FSC-A", "pns": ""},
        {"pnn": "FITC-A", "pns": "CD3"},
        {"pnn": "FITC-H", "pns": " CD3 "},
        {"pnn": "PE-A", "pns": "Channel 1"},
        {"pnn": "APC-A", "pns": "CD8"},
    ]

    def names(channels, *picks):
        r = [
            {"role": "viability", "channel": picks[0], "keep": "<"},
            {"role": "cd45", "channel": picks[1], "keep": ">"},
            *({"role": None, "channel": p, "keep": ">"} for p in picks[2:]),
        ]
        return js(
            f"const ch = {json.dumps(channels)}, r = {json.dumps(r)};"
            "return r.map((x, i) => rows.rowName(x, i, r, ch));"
        )

    pbmc = step["channels"]
    cases = {
        "two of one stain": (
            names(dup, None, None, "FITC-A", "FITC-H"),
            ["Viability dye", "CD45", "CD3 (FITC-A)", "CD3 (FITC-H)"],
        ),
        "one of them alone": (
            names(dup, None, None, "FITC-H", "APC-A"),
            ["Viability dye", "CD45", "CD3 (FITC-H)", "CD8"],
        ),
        "CD45 row on None": (
            names(pbmc, None, None, "FJComp-PerCP-A"),
            ["Viability dye", "CD45", "CD45 (FJComp-PerCP-A)"],
        ),
        "CD45 row on CD45": (names(pbmc, None, "FJComp-PerCP-A"), ["Viability dye", "CD45"]),
        "a $PnS like Channel n": (
            names(dup, None, None, None, "PE-A"),
            ["Viability dye", "CD45", "Channel 1", "Channel 1 (PE-A)"],
        ),
    }
    for case, (got, want) in cases.items():
        assert got == want, case
        assert len(set(got)) == len(got), case
    got = js(
        f"const ch = {json.dumps(dup)};"
        "return ['FITC-A', 'FITC-H', 'APC-A', 'FSC-A', 'Other'].map(p => rows.channelName(ch, p));"
    )
    assert got == ["CD3 (FITC-A)", "CD3 (FITC-H)", "CD8", "FSC-A", "Other"]


def test_a_channel_in_one_row_is_taken_in_the_others(js):
    got = js(
        "const r = [{role: 'viability', channel: 'A', keep: '<'}, {role: 'cd45', channel: 'B', keep: '>'},"
        " {role: null, channel: 'A', keep: '>'}, {role: null, channel: null, keep: '>'}];"
        "return {taken: [0, 1, 3].map(i => [...rows.taken(r, i)].sort()), chosen: rows.chosen(r),"
        " clashes: rows.clashes(r), none: rows.clashes(r.slice(0, 2))};"
    )
    assert got["taken"] == [["A", "B"], ["A"], ["A", "B"]]
    assert got["chosen"] == ["A", "B", "A"]
    assert got["clashes"] == ["A"] and got["none"] == []


def test_the_filters_are_one_per_row_with_a_line_in_row_order(js):
    """Every row with a channel, a histogram and a line gives one filter with that row's side;
    a row on None, without a line, or whose channel the set has no histogram for gives none."""
    got = js(
        "const r = [{role: 'viability', channel: 'A', keep: '<'}, {role: 'cd45', channel: 'B', keep: '>'},"
        " {role: null, channel: 'C', keep: '>'}, {role: null, channel: null, keep: '>'},"
        " {role: null, channel: 'D', keep: '<'}, {role: null, channel: 'E', keep: '<'}];"
        "const lines = {A: 1.5, C: 300, D: 4, E: -2, F: 9};"
        "return rows.rowFilters(r, lines, c => c !== 'D');"
    )
    assert got == [
        {"column": "A", "op": "<", "value": 1.5},
        {"column": "C", "op": ">", "value": 300},
        {"column": "E", "op": "<", "value": -2},
    ]
