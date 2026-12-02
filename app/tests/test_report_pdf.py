"""A report's PDF, drawn in this process from the public PBMC run r3 (the web's fixtures: its run
record, plot and cells payloads), read back with tests/pdftext.py: every page is 595.28 x 792 pt,
vector, with its fonts embedded as TrueType; the cover and the contents point at each comparison's
first page; each comparison's pages print report.json's numbers and words, its side lines, its
labels beside the boxes, its tables row by row; a long chart or table continues on the next page
under its heading marked "continued" with nothing lost or repeated; A reads apart from B in
greyscale; the rcParams are left as they were; and no report module loads matplotlib on import,
so the API process never does."""

from __future__ import annotations

import itertools
import json
import re
import subprocess
import sys
from collections import Counter

import pytest

from dnapp.core.config import LOCAL_CAPS, REPORT_EDGE_LUMINANCE, REPORT_NUMBER_WRAP, REPORT_PAGE_IN
from dnapp.features.report import layout, numbers, pdf
from dnapp.features.report.jsfmt import fmt_int
from pdftext import read
from webjs import fixture

PAGE = [0.0, 0.0, 595.2755905512, 792.0]
SETS = [{"a": [2, 4], "b": [7]}, {"a": [1, 2, 3], "b": [4]}]


@pytest.fixture(scope="module")
def r3():
    return (
        fixture("GET__runs__r3__plot.json"),
        fixture("GET__runs__r3__cells.json"),
        fixture("GET__runs__r3.json"),
    )


def body_of(r3, comparisons: list[dict], title: str | None = "PBMC, two groups",
            gate: dict | None = None) -> dict:  # fmt: skip
    """report.json as the job builds it, from r3's payloads."""
    P, X, R = r3
    spec = {
        "pid": "p1", "created": "2026-11-30T19:22:00Z", "title": title, "gate": gate,
        "run": {"id": R["id"], "title": R["title"], "created": R["created"], "settings": R["settings"]},
        "comparisons": comparisons, "cap_total": LOCAL_CAPS.cells_max_total,
        "versions": {"package": "0.1.0a7", "app": "0.1.0a7"},
    }  # fmt: skip
    return numbers.build(spec, R["record"], P, X, lambda i: None)


def draw(body: dict, path) -> tuple[list, dict, list]:
    calls = []
    laid = pdf.draw(
        body, path, {"Title": body["cover"]["title"]}, lambda k, n: calls.append((k, n))
    )
    return read(path.read_bytes()), laid, calls


def squeeze(texts: list[str]) -> str:
    """The text with every space and line break gone: a wrapped cell or line still matches."""
    return re.sub(r"\s+", "", "".join(texts))


def in_order(flat: str, parts: list[str], start: int = 0) -> int:
    """Each of parts is found in flat after the one before it; the index past the last."""
    for p in parts:
        k = flat.find(squeeze([p]), start)
        assert k >= 0, (p, flat[start : start + 300])
        start = k + len(squeeze([p]))
    return start


def spans(laid: dict, total: int) -> list[range]:
    """The pages (0 on) of each comparison, from the contents' page numbers."""
    starts = [p for _, p in laid["contents"]] + [total + 1]
    return [range(a - 1, b - 1) for a, b in itertools.pairwise(starts)]


@pytest.fixture(scope="module")
def ten(r3, tmp_path_factory):
    """Each of r3's 8 clusters against the rest, then two sets of clusters against each other."""
    ks = [c["cluster"] for c in r3[0]["clusters"]]
    body = body_of(r3, [{"a": [c], "b": "rest"} for c in ks] + SETS)
    path = tmp_path_factory.mktemp("pdf") / "ten.pdf"
    pages, laid, calls = draw(body, path)
    return body, pages, laid, calls, path.read_bytes()


def test_the_reader_reads_back_known_text(tmp_path):
    """pdftext on matplotlib's own output: kerned pairs, bold, mono, two pages of other sizes,
    the characters the report prints, and the ones a PDF string escapes."""
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    known = [
        ["Cluster 5 vs the rest of the run", "AVAWAY To Ty: Wa kerned", "µ ↑ ↓ – · … é ±"],
        ["(paren) \\ back )(", "14,273 cells · 13.3% of the run", "1.23 [0.456, 7.89]"],
    ]
    kinds = [{}, {"fontweight": "bold"}, {"family": "DejaVu Sans Mono"}]
    path = tmp_path / "known.pdf"
    with matplotlib.rc_context(layout.RC), PdfPages(path) as out:
        for i, texts in enumerate(known):
            fig = Figure(figsize=(3 + i, 2))
            ax = fig.add_axes((0, 0, 1, 1))
            ax.set_axis_off()
            for j, (s, kw) in enumerate(zip(texts, kinds)):
                ax.text(0.05, 0.8 - 0.3 * j, s, fontsize=9, **kw)
            out.savefig(fig)
    pages = read(path.read_bytes())
    assert [p.texts for p in pages] == known
    assert [p.box for p in pages] == [[0.0, 0.0, 216.0, 144.0], [0.0, 0.0, 288.0, 144.0]]


def gate_g1() -> dict:
    """The gate the app's report gives report.json: g1 of the web's fixtures."""
    g1 = fixture("GET__flow__gates__g1.json")
    return {"id": "g1", "settings": g1["settings"], "files": g1["files"],
            "channels": g1["files"][0]["channels"]}  # fmt: skip


@pytest.fixture(scope="module")
def each(r3, tmp_path_factory):
    """Each of r3's 8 clusters against the rest, with the gate the app's report has: the cover
    of a real report, its Gate section too."""
    ks = [c["cluster"] for c in r3[0]["clusters"]]
    body = body_of(r3, [{"a": [c], "b": "rest"} for c in ks], gate=gate_g1())
    pages, laid, _ = draw(body, tmp_path_factory.mktemp("pdf") / "each.pdf")
    return body, pages, laid


def test_every_page_is_the_set_size_vector_and_embedded(ten):
    body, pages, laid, calls, raw = ten
    assert REPORT_PAGE_IN[0] * 72 == pytest.approx(PAGE[2], abs=1e-9)
    # the cover on one page; each comparison of r3's 32 markers and 4 files on three: its chart,
    # then its cells per file and its numbers, shared evenly over two
    assert len(pages) == laid["pages"] == 1 + 3 * len(body["comparisons"])
    assert all(p.box == PAGE for p in pages)
    assert b"/FontFile2" in raw  # TrueType, embedded
    assert b"/Type3" not in raw and b"/Subtype /Image" not in raw  # no bitmap glyphs or images
    assert calls == [(k, len(pages)) for k in range(len(pages))]  # progress after every page


def test_the_cover_and_contents_point_at_each_comparison(ten):
    body, pages, laid, _, _ = ten
    c, n = body["cover"], len(body["comparisons"])
    cover = squeeze([t for p in pages[: spans(laid, len(pages))[0].start] for t in p.texts])
    end = in_order(cover, [c["title"], *c["lines"], "Run", *[x for r in c["run"] for x in r]])
    in_order(cover, [x for r in c["files"]["rows"] for x in r], end)
    for (title, page), cmp in zip(laid["contents"], body["comparisons"]):
        assert title.endswith(cmp["title"])
        assert squeeze([title, str(page)]) in cover
    for i, (cmp, span) in enumerate(zip(body["comparisons"], spans(laid, len(pages)))):
        assert pages[span.start].texts[0] == f"Comparison {i + 1} of {n}: {cmp['title']}"
        assert all(f"Page {k + 1} of {len(pages)}" in pages[k].texts[-1] for k in span)


def test_each_comparison_prints_the_numbers_of_report_json(ten):
    body, pages, laid, _, _ = ten
    for cmp, span in zip(body["comparisons"], spans(laid, len(pages))):
        flat = squeeze([t for k in span for t in pages[k].texts])
        A, B = cmp["sides"]["a"], cmp["sides"]["b"]
        at = in_order(flat, [A["line"], B["line"]])
        # the chart: each marker's label beside A's box, then B's
        at = in_order(
            flat, [t for m in cmp["markers"] for t in (m["a_text"], m["b_text"]) if t], at
        )
        at = in_order(flat, cmp["notes"], at)
        at = in_order(flat, [b[k] for b in cmp["bars"] for k in ("a_text", "b_text")], at)
        at = in_order(flat, [x for r in cmp["table"]["rows"] for x in r], at)
        at = in_order(flat, [cmp["summary"], *cmp["numbers"]["head"]], at)
        in_order(flat, [x for r in cmp["numbers"]["rows"] for x in r], at)
        # exact cells everywhere; a sampled count only as "N sampled"
        assert A["line"].endswith(f" · {fmt_int(A['sampled'])} sampled")
        assert f"{fmt_int(A['cells'])} cells" in A["line"]
        assert cmp["summary"] == (
            f"A: {fmt_int(A['cells'])} cells ({fmt_int(A['sampled'])} sampled) · "
            f"B: {fmt_int(B['cells'])} cells ({fmt_int(B['sampled'])} sampled)"
        )
        # the boxes' note: each side's sampled cells beside its exact cells
        assert cmp["notes"][0] == (
            f"{fmt_int(A['sampled'])} sampled of A's {fmt_int(A['cells'])} cells, "
            f"{fmt_int(B['sampled'])} sampled of B's {fmt_int(B['cells'])} cells, "
            "each counted as its file's kept over sampled cells."
        )


def test_no_p_values_anywhere(ten):
    _, pages, *_ = ten
    text = "\n".join(p.text for p in pages).lower()
    for word in ("p-value", "p value", "p =", "p<", "p <", "significan", "t-test", "wilcoxon"):
        assert word not in text


def test_the_screens_numbers_for_cluster_5_against_the_rest(ten):
    """The r3 numbers the box plots tab shows for cluster 5 (test_report_parity_web.py holds
    every one of them against stats.js), here as the PDF prints them."""
    body, pages, laid, _, _ = ten
    i = next(i for i, c in enumerate(body["comparisons"]) if c["a"] == [5] and c["b"] == "rest")
    cmp, span = body["comparisons"][i], spans(laid, len(pages))[i]
    flat = squeeze([t for k in span for t in pages[k].texts])
    for m in cmp["markers"]:
        assert squeeze([m["label"], *m["row"][1:]]) in flat


def test_a_long_chart_and_table_continue_under_their_heading(r3, tmp_path, monkeypatch):
    """Half-height pages and ten markers a page: every chart row and table row is printed once,
    in order, and each page a section runs onto repeats its heading marked continued."""
    monkeypatch.setattr(layout, "BOTTOM", layout.H * 0.5)
    monkeypatch.setattr(pdf, "REPORT_MARKERS_PER_PAGE", 10)
    body = body_of(r3, [{"a": [5], "b": "rest"}])
    pages, laid, _ = draw(body, tmp_path / "long.pdf")
    cmp = body["comparisons"][0]
    texts = [t for p in pages for t in p.texts]
    marker_pages = [p for p in pages if any(t.startswith("Markers: A and B") for t in p.texts)]
    assert len(marker_pages) == -(-len(cmp["markers"]) // 10)
    for p in marker_pages[1:]:
        assert "Markers: A and B (continued)" in p.texts
        assert f"Comparison 1 of 1: {cmp['title']} (continued)" in p.texts
        assert "Median [Q1, Q3]" in p.texts
    boxed = [t for m in cmp["markers"] for t in (m["a_text"], m["b_text"]) if t]
    assert Counter(t for t in texts if t in set(boxed)) == Counter(boxed)  # none lost or repeated
    in_order(squeeze(texts), boxed)
    heads = [p for p in pages if "Numbers (continued)" in p.texts]
    assert heads
    assert all(squeeze(cmp["numbers"]["head"]) in squeeze(p.texts) for p in heads)  # header again
    in_order(squeeze(texts), [x for r in cmp["numbers"]["rows"] for x in r])
    assert all(p.box == PAGE for p in pages) and laid["pages"] == len(pages)


def few(X: dict, keep: dict[int, int]) -> dict:
    """r3's cells payload with only the first keep[c] sampled cells of each cluster c in keep."""
    seen: dict[int, int] = {}
    rows = []
    for i, c in enumerate(X["cluster"]):
        seen[c] = seen.get(c, 0) + 1
        if c not in keep or seen[c] <= keep[c]:
            rows.append(i)
    n = X["n"]
    out = {
        k: [v[i] for i in rows] if isinstance(v, list) and len(v) == n else v for k, v in X.items()
    }
    return out | {"n": len(rows)}


def test_a_comparison_without_a_box_on_either_side_has_no_chart(r3, tmp_path):
    """Clusters 1 and 2 with 3 and 4 sampled cells: neither side of 1 vs 2 has a box, so that
    comparison has no markers chart and no Numbers table, only its notes saying why, its sides
    and its cells per file; the report's other comparisons are drawn as always (the job used to
    fail on the first and lose them all)."""
    P, X, R = r3
    body = body_of((P, few(X, {1: 3, 2: 4}), R), [{"a": [1], "b": [2]}, {"a": [1], "b": "rest"},
                                                  {"a": [3], "b": "rest"}])  # fmt: skip
    pages, laid, _ = draw(body, tmp_path / "thin.pdf")
    texts = [[t for k in span for t in pages[k].texts] for span in spans(laid, len(pages))]
    none, half, full = body["comparisons"]
    assert none["x_range"] is None and not any(m["a"] or m["b"] for m in none["markers"])
    assert not any(t.startswith(("Markers: A and B", "Numbers")) for t in texts[0])
    flat = squeeze(texts[0])
    at = in_order(flat, [none["sides"]["a"]["line"], none["sides"]["b"]["line"], *none["notes"]])
    in_order(flat, [x for r in none["table"]["rows"] for x in r], at)
    # each note leads with the side's exact cells, as the box plots tab's note for a cluster does
    for key, k, n in (("A", "a", 3), ("B", "b", 4)):
        cells = fmt_int(none["sides"][k]["cells"])
        assert none["sides"][k]["sampled"] == n and float(cells.replace(",", "")) > n
        assert (
            f"{key} has {cells} cells, but only {n} of the sampled cells fall in it; a box needs 5, "
            f"so {key} has no boxes."
        ) in none["notes"]
    for cmp, ts in ((half, texts[1]), (full, texts[2])):  # the others keep their chart and table
        assert "Markers: A and B" in ts and "Numbers" in ts
        in_order(squeeze(ts), [t for m in cmp["markers"] for t in (m["a_text"], m["b_text"]) if t])
    assert all(m["a"] is None and m["b"] for m in half["markers"])  # A's 3 cells: B's boxes only


def test_every_page_of_a_markers_chart_names_each_sides_cells(r3, tmp_path, monkeypatch):
    """The chart's key gives each side's exact cells, as the box plots tab's key does, with its
    sampled cells after them, and every page the chart runs onto repeats it."""
    monkeypatch.setattr(pdf, "REPORT_MARKERS_PER_PAGE", 10)
    body = body_of(r3, [{"a": [2, 4], "b": [7]}])
    pages, _, _ = draw(body, tmp_path / "keys.pdf")
    cmp = body["comparisons"][0]
    A, B = cmp["sides"]["a"], cmp["sides"]["b"]
    assert (
        A["key"] == f"Clusters 2+4 · {fmt_int(A['cells'])} cells · {fmt_int(A['sampled'])} sampled"
    )
    assert B["key"] == f"Cluster 7 · {fmt_int(B['cells'])} cells · {fmt_int(B['sampled'])} sampled"
    charted = [p for p in pages if any(t.startswith("Markers: A and B") for t in p.texts)]
    assert len(charted) == -(-len(cmp["markers"]) // 10) > 1
    for p in charted:
        in_order(squeeze(p.texts), [f"A: {A['key']}", f"B: {B['key']}", "Median [Q1, Q3]"])


def test_a_and_b_bars_share_one_scale(r3, tmp_path, monkeypatch):
    """Cells per file: every bar of A and of B is drawn to one scale, as the box plots tab draws
    its bars, so a bar twice as long holds twice the cells, whichever side it is on."""
    lengths = []
    real = pdf.put_rect

    def spy(ax, x, y, w, h, face, edge_, lw):
        if h == pdf.BAR_H:
            lengths.append(w)
        return real(ax, x, y, w, h, face, edge_, lw)

    monkeypatch.setattr(pdf, "put_rect", spy)
    body = body_of(r3, [{"a": [5], "b": "rest"}])
    pages, _, _ = draw(body, tmp_path / "bars.pdf")
    cells = [b[k] for b in body["comparisons"][0]["bars"] for k in ("a", "b")]
    assert len(lengths) == len(cells) and min(cells) > 0
    per_cell = [w / n for w, n in zip(lengths, cells)]
    assert max(per_cell) == pytest.approx(min(per_cell), rel=1e-12)
    assert "A's and B's bars share one scale." in [t for p in pages for t in p.texts]


def test_the_numbers_line_sits_under_its_heading(ten):
    """The line of each side's cells and sampled cells captions the Numbers table: it follows the
    table's heading, not the note under the table before it."""
    body, pages, laid, _, _ = ten
    for cmp, span in zip(body["comparisons"], spans(laid, len(pages))):
        texts = [t for k in span for t in pages[k].texts]
        i = texts.index("Numbers")
        assert texts[i + 1] == cmp["summary"]
        assert texts[i - 1] == "On the All files row, each % is of the run."


def test_the_contents_sit_on_the_first_page_under_the_title(each, r3, tmp_path):
    """The contents follow the title and its lines on page 1, never alone on a page of their
    own; a report of one comparison has none, its comparison starting on page 2."""
    body, pages, laid = each
    c = body["cover"]
    first = pages[0].texts
    at = first.index("Contents")
    assert squeeze(first[:at]) == squeeze([c["title"], *c["lines"]])
    for title, page in laid["contents"]:
        assert squeeze([title, str(page)]) in squeeze(first)
    one = body_of(r3, [{"a": [5], "b": "rest"}])
    alone, laid1, _ = draw(one, tmp_path / "one.pdf")
    assert not any(t.startswith("Contents") for p in alone for t in p.texts)
    assert laid1["contents"] == [[f"1. {one['comparisons'][0]['title']}", 2]]
    assert alone[1].texts[0] == f"Comparison 1 of 1: {one['comparisons'][0]['title']}"


@pytest.mark.parametrize("name", ["ten", "each"])
def test_no_page_is_mostly_empty_or_ends_in_a_heading(name, request):
    """A report of r3's comparisons, with its gate on the cover or not: the cover is one page,
    every page is at least half full, nothing runs past the foot of a page, and no heading,
    caption or header row is the last thing on one, as drawn."""
    body, pages, *_ = request.getfixturevalue(name)
    placed, _ = pdf.lay_out(body)
    assert len(placed) == len(pages) == 1 + 3 * len(body["comparisons"])
    room = layout.TOP - layout.BOTTOM
    for k, page in enumerate(placed):
        low = min(top - it.h for top, it in page)
        assert low >= layout.BOTTOM - 1e-9, k
        assert (layout.TOP - low) / room >= 0.5, (k, (layout.TOP - low) / room)
        assert not page[-1][1].head, k


class Ax:
    """Axes that keep each text drawn on them, (x, baseline, text), so a page laid out can be
    read without drawing it."""

    def __init__(self):
        self.texts: list[tuple[float, float, str]] = []

    def text(self, x, y, s, **kw):
        self.texts.append((x, y, s))

    def add_line(self, line):
        return None

    def add_patch(self, patch):
        return None


def texts_of(page) -> list[tuple[float, float, str]]:
    ax = Ax()
    for top, item in page:
        item.draw(ax, top)
    return ax.texts


def fill_of(page) -> float:
    """How full a laid-out page is, from its top to the foot of its lowest item."""
    return (layout.TOP - min(top - it.h for top, it in page)) / (layout.TOP - layout.BOTTOM)


COVER_SECTIONS = ("Run", "How the numbers are made", "Files", "Gate",
                  "Settings that shaped the clusters")  # fmt: skip


@pytest.mark.parametrize("n", [13, 36])
def test_a_cover_of_many_comparisons_leaves_no_page_mostly_empty(r3, n):
    """With the gate on it, as the app's report has. 13 comparisons (as report p3 of r2's 13
    clusters, whose last settings ran onto a page of their own) keep the cover on one page, its
    runs of short terms and values two to a line; 36 run it onto a second page, which starts at a
    section with the contents whole on the first, and neither page is mostly empty."""
    ks = [c["cluster"] for c in r3[0]["clusters"]]
    pairs = [{"a": [a], "b": [b]} for a, b in itertools.combinations(ks, 2)]
    body = body_of(r3, ([{"a": [c], "b": "rest"} for c in ks] + pairs)[:n], gate=gate_g1())
    placed, contents = pdf.lay_out(body)
    cover = placed[: contents[0][1] - 1]
    assert len(cover) == (1 if n == 13 else 2)
    read = [texts_of(page) for page in cover]
    assert "Contents" in [s for _, _, s in read[0]]
    assert not any(s.endswith("(continued)") for page in read for _, _, s in page)
    for k, page in enumerate(cover):
        assert fill_of(page) >= 0.5, (k, fill_of(page))
        assert not page[-1][1].head, k
    if len(cover) == 2:
        assert read[1][0][2] in COVER_SECTIONS
    at = {s: (x, y) for page in read for x, y, s in page}
    settings = dict(body["cover"]["settings"])
    assert "dn_num1" in settings and "dn_num2" in settings
    assert at["dn_num1"][1] == at["dn_num2"][1] and at["dn_num1"][0] < at["dn_num2"][0]


def test_every_page_a_comparison_runs_onto_names_it_first(ten):
    body, pages, laid, _, _ = ten
    n = len(body["comparisons"])
    for i, (cmp, span) in enumerate(zip(body["comparisons"], spans(laid, len(pages)))):
        assert len(span) > 1
        for k in span[1:]:
            assert pages[k].texts[0] == f"Comparison {i + 1} of {n}: {cmp['title']} (continued)"


def test_no_text_is_smaller_than_7_points(r3, tmp_path, monkeypatch):
    sizes = []
    real = pdf.put_text

    def spy(ax, x, base, s, size, color=None, ha="left", mono=False, bold=False):
        sizes.append(size)
        return real(ax, x, base, s, size, color, ha, mono, bold)

    monkeypatch.setattr(pdf, "put_text", spy)
    draw(body_of(r3, [*SETS, {"a": [5], "b": "rest"}]), tmp_path / "sizes.pdf")
    assert sizes and min(sizes) >= 7.0
    assert min(layout.SIZE.values()) >= 7.0


def test_the_files_table_keeps_each_file_beside_its_number(r3, tmp_path, monkeypatch):
    """The cover's Files table gives its spare width to the File column, so the narrow # column
    stays beside the names it numbers."""
    seen = []
    real = pdf.put_text

    def spy(ax, x, base, s, size, color=None, ha="left", mono=False, bold=False):
        seen.append((s, x))
        return real(ax, x, base, s, size, color, ha, mono, bold)

    monkeypatch.setattr(pdf, "put_text", spy)
    body = body_of(r3, [{"a": [1], "b": "rest"}])
    draw(body, tmp_path / "files.pdf")
    at = dict(reversed(seen))  # each text's first x
    names = [r[1] for r in body["cover"]["files"]["rows"]]
    assert at["File"] - at["#"] < 24
    assert all(at[n] == at["File"] for n in names)


def drawn_table(monkeypatch, head: list[str], rows: list[list[str]]) -> list[str]:
    """The texts a table draws, in order (a cell's lines, column by column, row by row)."""
    drawn = []
    monkeypatch.setattr(pdf, "put_text", lambda ax, x, base, s, *a, **k: drawn.append(s))
    monkeypatch.setattr(pdf, "put_line", lambda *a, **k: None)
    b = pdf.Builder(pdf.Fonts())
    b.flow.page()
    b.table("Numbers", head, rows, right_from=1)
    for page in b.flow.pages:
        for top, it in page:
            it.draw(None, top)
    return drawn


NUMBERS_HEAD = ["Marker", "A median", "A Q1 to Q3", "A whiskers", "B median", "B Q1 to Q3",
                "B whiskers", "A vs B"]  # fmt: skip
NUMBERS = ["3.027", "2.777 to 3.254", "-0.9405 to 2.899", "2.883", "2.478 to 3.187",
           "-0.4975 to 4.376", "higher"]  # fmt: skip


def test_a_wide_table_breaks_one_long_name_rather_than_wrap_every_number(monkeypatch):
    """A Numbers table wider than the page for one long marker name: the Marker column narrows
    below that name's longest word, which breaks after its hyphens, rather than leave the
    number columns too narrow for their ranges, which would wrap in every row. The ranges and
    headers stay on one line, as they did before the column kept its longest word whole."""
    word = "(FJComp-PE-Dazzle594-Extra-Long-A)"
    rows = [["IgM " + word, *NUMBERS]] + [[f"CD{k}", *NUMBERS] for k in range(3, 9)]
    drawn = drawn_table(monkeypatch, NUMBERS_HEAD, rows)
    assert all(h in drawn for h in NUMBERS_HEAD)
    assert all(drawn.count(v) >= len(rows) for v in NUMBERS)
    pieces = drawn[drawn.index("IgM") + 1 : drawn.index(NUMBERS[0])]
    assert "".join(pieces) == word and len(pieces) > 1
    assert all(p.endswith("-") for p in pieces[:-1])


class Mono(layout.Fonts):
    """Every character 5 points wide, so a test lays a table out to the point."""

    def __init__(self):
        self.width = lambda s, size, mono=False, bold=False: 5.0 * len(s)


def test_a_long_word_breaks_after_a_hyphen_and_leaves_no_scrap():
    """A word wider than its column breaks after the last hyphen that fits, unless that leaves
    a scrap of two characters ('A)' of '(FJComp-PE-Dazzle594-A)'): then after the one before."""
    assert Mono().wrap("IgM (FJComp-PE-Dazzle594-A)", 105, 7.2) == [
        "IgM", "(FJComp-PE-", "Dazzle594-A)",
    ]  # fmt: skip


@pytest.mark.parametrize(("long_names", "numbers_whole"), [(2, True), (6, False)])
def test_numbers_stay_whole_unless_the_names_would_stand_far_taller(
    monkeypatch, long_names, numbers_whole
):
    """Ten rows on a page 204.5 points wide. With the range column whole, each long name
    ('CD10 (FJComp-ABCDEFGH)', 116 points with its pad) breaks onto two lines; with the names
    whole, the one wide range wraps onto two. Two long names cost one line more than the wrap
    (13 to 12), within REPORT_NUMBER_WRAP: the numbers stay whole. Six cost five more (17 to
    12): the range wraps and the names stay whole."""
    monkeypatch.setattr(pdf, "WIDTH", 204.5)
    monkeypatch.setattr(pdf, "Fonts", Mono)
    wide, short = "1.11111 to 2.22222", "1.1 to 2.2"
    names = [f"CD1{k} (FJComp-ABCDEFGH)" if k < long_names else f"CD{k}" for k in range(10)]
    rows = [[name, wide if k == 9 else short] for k, name in enumerate(names)]
    assert 13 / 12 <= REPORT_NUMBER_WRAP < 17 / 12  # the two cases fall either side of it
    drawn = drawn_table(monkeypatch, ["Marker", "A"], rows)
    assert (wide in drawn) is numbers_whole
    assert all((name in drawn) is not numbers_whole for name in names[:long_names])


def test_a_wide_table_wraps_its_numbers_rather_than_stack_every_name(monkeypatch):
    """Ranges wider together than the page wrap however narrow the Marker column goes, so it
    keeps its names whole rather than stack each one three lines deep at 48 points."""
    head = ["Marker", *(f"R{k} whiskers" for k in range(7))]
    rows = [[f"CD{k} (FJComp-BUV395-A)", *["-0.9405 to 2.899"] * 7] for k in range(10)]
    drawn = drawn_table(monkeypatch, head, rows)
    assert sum("(FJComp-BUV395-A)" in s for s in drawn) == len(rows)  # each name's word whole
    assert "-0.9405 to 2.899" not in drawn


def test_the_cover_names_the_live_cells_channels_as_the_app_does(r3):
    """The channel left out (the viability dye) and the row filters the Live cells step set are
    named on the cover as the app's cluster form names a channel, its stain then its $PnN, like
    Channels clustered's markers: from the run's own channels, then the gate's first file. With
    the gate deleted, a channel the run did not cluster keeps its $PnN."""
    P, X, R = r3
    dye, igg = "FJComp-LIVE DEAD Blue-A", "FJComp-Alexa Fluor 647-A"
    rec = R["record"]
    at = rec["channels"].index(dye)
    record = rec | {
        "settings": rec["settings"] | {"exclude_channels": [dye]},
        "channels": rec["channels"][:at] + rec["channels"][at + 1 :],
        "labels": rec["labels"][:at] + rec["labels"][at + 1 :],
    }
    filters = [
        {"column": igg, "op": "<", "value": 518100},
        {"column": dye, "op": "<", "value": 2000},
    ]
    g1 = fixture("GET__flow__gates__g1.json")
    gate = {"id": "g1", "settings": g1["settings"], "files": g1["files"],
            "channels": g1["files"][0]["channels"]}  # fmt: skip

    def settings_of(gate):
        spec = {
            "pid": "p1", "created": "2026-11-30T19:22:00Z", "title": None, "gate": gate,
            "run": {"id": R["id"], "title": R["title"], "created": R["created"],
                    "settings": R["settings"] | {"row_filters": filters, "exclude_channels": [dye]}},
            "comparisons": [], "cap_total": LOCAL_CAPS.cells_max_total,
            "versions": {"package": "0.1.0a7", "app": "0.1.0a7"},
        }  # fmt: skip
        return dict(numbers.build(spec, record, P, X, lambda i: None)["cover"]["settings"])

    named = settings_of(gate)
    assert named["Channels left out"] == "DEAD (FJComp-LIVE DEAD Blue-A)"
    assert named["Row filters"] == (
        "IgG (FJComp-Alexa Fluor 647-A) < 518,100; DEAD (FJComp-LIVE DEAD Blue-A) < 2,000"
    )
    bare = settings_of(None)
    assert bare["Channels left out"] == dye
    assert bare["Row filters"] == f"IgG (FJComp-Alexa Fluor 647-A) < 518,100; {dye} < 2,000"


def test_the_layout_reports_each_comparison_and_can_stop_before_a_page(r3, tmp_path):
    """draw lays out every page before it draws one, which takes seconds for a long report; it
    calls on_laid after each comparison is laid out, so the job moves its bar and checks for a
    cancel there too, and a stop raised then ends it before any page is written."""
    body = body_of(r3, [{"a": [c], "b": "rest"} for c in (1, 2, 3)])
    calls = []
    pdf.draw(body, tmp_path / "laid.pdf", {}, lambda k, n: calls.append(("page", k, n)),
             lambda i, n: calls.append(("laid", i, n)))  # fmt: skip
    assert calls[:3] == [("laid", 0, 3), ("laid", 1, 3), ("laid", 2, 3)]
    assert calls[3:] and all(c[0] == "page" for c in calls[3:])

    class Stop(Exception):
        pass

    def stop(i, n):
        if i == 1:
            raise Stop

    def page(k, n):
        raise AssertionError("a page was drawn")

    with pytest.raises(Stop):
        pdf.draw(body, tmp_path / "stopped.pdf", {}, page, stop)
    assert not (tmp_path / "stopped.pdf").exists()


def test_a_reads_apart_from_b_in_greyscale(r3):
    """A is filled with its cluster's colour and outlined in it darkened to a luminance of at most
    REPORT_EDGE_LUMINANCE; B is an outline in grey with no fill. So a pale cluster colour still
    prints a dark edge, and the fill tells A from B on a greyscale printer."""

    def luminance(rgb):
        lin = [layout._lin(c) for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    for c in r3[0]["clusters"]:
        assert luminance(layout.edge(c["color"])) <= REPORT_EDGE_LUMINANCE + 1e-12
        assert layout.fill(c["color"])[3] > 0
    assert luminance(layout.edge("#ffff99")) <= REPORT_EDGE_LUMINANCE + 1e-12  # a pale yellow


def test_the_two_labels_of_a_markers_row_never_touch(r3, tmp_path, monkeypatch):
    """Each marker's median [Q1, Q3] for A, then for B, in mono at the right of the chart: the
    ink of A's line ends at least a point above B's, and B's a point above the next marker's A
    (the real PDF of 32 markers on a page had them overlapping)."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath

    seen = []
    real = pdf.put_text

    def spy(ax, x, base, s, size, color=None, ha="left", mono=False, bold=False):
        if mono and ha == "right":
            seen.append((base, s, size))
        return real(ax, x, base, s, size, color, ha, mono, bold)

    monkeypatch.setattr(pdf, "put_text", spy)
    body = body_of(r3, [{"a": [1], "b": "rest"}], title=None)
    draw(body, tmp_path / "rows.pdf")
    ms = body["comparisons"][0]["markers"]
    texts = [t for m in ms for t in (m["a_text"], m["b_text"]) if t]
    lines = [x for x in seen if x[1] in texts and x[1] != "Median [Q1, Q3]"]
    assert [s for _, s, _ in lines] == texts  # one A line and one B line per marker, in order
    mono = FontProperties(family="DejaVu Sans Mono")
    ink = [TextPath((0, base), s, size=size, prop=mono).get_extents() for base, s, size in lines]
    gaps = [upper.y0 - lower.y1 for upper, lower in itertools.pairwise(ink) if upper.y0 > lower.y0]
    assert len(gaps) >= len(ms)  # every pair on one page, so each A sits above its B
    assert min(gaps) >= 1.0, min(gaps)


def test_drawing_leaves_the_rcparams_as_they_were(r3, tmp_path):
    import matplotlib

    before = dict(matplotlib.rcParams)
    body = body_of(r3, [{"a": [1], "b": [3]}], title=None)
    draw(body, tmp_path / "one.pdf")
    assert dict(matplotlib.rcParams) == before
    # pyplot's global state stays out of the worker: a fresh process draws the same PDF and
    # never imports it (in this one another test may have)
    (tmp_path / "body.json").write_text(json.dumps(body), encoding="utf-8")
    code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from dnapp.features.report import pdf\n"
        "body = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
        "pdf.draw(body, Path(sys.argv[2]), {}, lambda k, n: None)\n"
        "print(json.dumps(['matplotlib' in sys.modules, 'matplotlib.pyplot' in sys.modules]))\n"
    )
    args = [sys.executable, "-c", code, str(tmp_path / "body.json"), str(tmp_path / "two.pdf")]
    done = subprocess.run(args, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [True, False]
    assert (tmp_path / "two.pdf").read_bytes().startswith(b"%PDF-")


def test_no_report_module_loads_matplotlib_on_import():
    """The API process imports the report's router, service and worker module (and through them
    numbers, stats, layout and pdf by name); none may load matplotlib until a job draws."""
    code = (
        "import sys, json\n"
        "import dnapp.main\n"
        "from dnapp.features.report import layout, numbers, pdf, router, service, stats, worker\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] == 'matplotlib')))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == []
