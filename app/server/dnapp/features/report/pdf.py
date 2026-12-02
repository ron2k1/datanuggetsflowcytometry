"""A report's PDF from its report.json (numbers.py): a cover, then per comparison its sides, its
markers chart in the box plots tab's style, its cells per file and its numbers. Every page is
A4's width by US Letter's height, vector only, with matplotlib's own DejaVu fonts embedded as
TrueType (fonttype 42), so its text can be searched and copied. Text, tables and charts flow down
the page and continue on the next with their heading marked "continued" and their header row
repeated; a layout pass numbers the pages before any is drawn, for the contents and the footer.

Only the job's worker imports this module, inside report_work: the API process never loads
matplotlib. Every rcParam is set in an rc_context, so a worker that later runs a gate or a flow
job draws its figures as before, and every page's Figure is dropped once saved."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from dnapp.core.config import (
    REPORT_FOOTER_TITLE_MAX,
    REPORT_MARKERS_PER_PAGE,
    REPORT_NUMBER_WRAP,
    REPORT_PAGE_IN,
)
from dnapp.features.report.jsfmt import fmt_num
from dnapp.features.report.layout import (
    BAR,
    BAR_H,
    INK,
    KV_SEP,
    KV_TERM_2,
    LEAD,
    LEFT,
    PAIR,
    PAIR_BOX,
    PAIR_HALF,
    PAIR_TEXT,
    RC,
    RIGHT,
    SIZE,
    TABLE_PAD,
    WIDTH,
    Flow,
    Fonts,
    H,
    Item,
    M,
    W,
    edge,
    fill,
    filled,
    gap,
    noop,
    put_line,
    put_rect,
    put_text,
)


class Builder:
    """Turns report.json into items on a Flow."""

    def __init__(self, fonts: Fonts):
        self.f = fonts
        self.flow = Flow()

    # -- text --

    def lines(self, text, size, color=None, bold=False, indent=0.0, width=WIDTH, mono=False):
        """A paragraph as one item per line, so it can break across pages."""
        lead = size * LEAD
        out = []
        for line in self.f.wrap(text, width - indent, size, mono, bold):
            out.append(Item(lead, lambda ax, top, s=line: put_text(
                ax, LEFT + indent, top - size, s, size, color, mono=mono, bold=bold)))  # fmt: skip
        return out

    def heading(self, text: str, size=SIZE["h2"], rule=True) -> list[Item]:
        items = self.lines(text, size, bold=True)

        def draw_rule(ax, top):
            put_line(ax, [LEFT, RIGHT], [top - 3, top - 3], INK["line"], 0.6)

        return [gap(6), *items, Item(8, draw_rule if rule else noop)]

    def kv(self, rows: list[list[str]], term_w: float = 118.0) -> list[Item]:
        """Terms and their values, a row each. A short row (its value on one line of a column's
        width, its term within KV_TERM_2) takes half the page: when every row of more than two is
        short, as a gate's settings are, they sit in two columns, down the first and then the
        next; among long rows, each run of two short rows or more sits two to a line, left then
        right, and the long rows' values start where the left column's do when their terms fit."""
        size, lead = SIZE["body"], SIZE["body"] * LEAD
        col_w = (WIDTH - KV_SEP) / 2
        halves = [(LEFT, KV_TERM_2, col_w), (LEFT + col_w + KV_SEP, KV_TERM_2, col_w)]

        def fits(term) -> bool:
            return self.f.width(str(term), size) <= KV_TERM_2 - 8

        short = [self.f.width(str(v), size) <= col_w - KV_TERM_2 and fits(t) for t, v in rows]
        lines: list[tuple[list | None, list]] = []  # (columns, None for the page's width; rows)
        if all(short) and len(rows) > 2:
            per = -(-len(rows) // 2)
            lines = [(halves, [rows[r], *rows[r + per : r + per + 1]]) for r in range(per)]
        else:
            i, n = 0, len(rows)
            while i < n:
                j = i
                while j < n and short[j] and not all(short):
                    j += 1
                if j - i >= 2:
                    lines += [(halves, rows[k : min(k + 2, j)]) for k in range(i, j, 2)]
                    i = j
                else:
                    lines.append((None, [rows[i]]))
                    i += 1
        paired = any(cols is not None for cols, _ in lines)
        whole = all(fits(r[0][0]) for cols, r in lines if cols is None)
        full = [(LEFT, KV_TERM_2 if paired and whole else term_w, WIDTH)]
        out = []
        for cols, pair in lines:
            cells = []
            for (x, tw, w), (term, text) in zip(cols or full, pair):
                cells.append((x, tw, self.f.wrap(str(term), tw - 8, size),
                              self.f.wrap(str(text), w - tw, size)))  # fmt: skip

            def draw(ax, top, cells=cells):
                for x, tw, terms, vals in cells:
                    for i, t in enumerate(terms):
                        put_text(ax, x, top - size - i * lead, t, size, INK["fg2"])
                    for i, v in enumerate(vals):
                        put_text(ax, x + tw, top - size - i * lead, v, size)

            tall = max(max(len(t), len(v)) for _, _, t, v in cells)
            out.append(Item(tall * lead + 2, draw))
        return out

    # -- tables --

    def _fit(self, cells_, nat: list[float], least: list[float], right_from: int,
             steps: int = 16) -> list[float]:  # fmt: skip
        """Column widths for a table wider than the page. The text columns give way, widest
        first, to their longest word and then on to 48 points (a long word breaking after a
        hyphen); the number columns take the rest, down to their longest word (wrapping at their
        spaces); a table still too wide scales down. How much the text columns give is chosen
        from steps + 1 even shares: the one whose rows stand the fewest lines, its lines counted
        REPORT_NUMBER_WRAP times over where a number in a row wraps (a header may wrap freely),
        then the one with the fewest number cells wrapped, then the one that narrows the text
        least. So names break (after a hyphen, where a word must) to keep the numbers whole, and
        the numbers wrap only where every name would otherwise stack three or four lines deep."""
        size, pad, n = SIZE["table"], TABLE_PAD, len(nat)
        text, nums = range(right_from), range(right_from, n)
        over = sum(nat) - WIDTH
        order = sorted(text, key=lambda c: -nat[c])
        floors = ([max(48.0, w) for w in least], [48.0] * n)
        most = min(over, sum(max(nat[c] - 48.0, 0.0) for c in text))

        def plan(give_text: float) -> list[float]:
            w, rest = list(nat), give_text
            for floor in floors:
                for c in order:
                    take = min(rest, max(w[c] - floor[c], 0.0))
                    w[c] -= take
                    rest -= take
            left = over - give_text
            give = sum(w[c] - least[c] for c in nums)
            if left > 0 and give > 0:
                part = min(1.0, left / give)
                for c in nums:
                    w[c] -= (w[c] - least[c]) * part
            # the tolerance keeps a rounding error from scaling a column below its widest cell
            return [x * WIDTH / sum(w) for x in w] if sum(w) > WIDTH + 1e-6 else w

        def cost(k: int):
            w = plan(most * k / steps)
            lines = [
                [len(self.f.wrap(str(v), w[c] - pad, size, bold=b)) for c, v in enumerate(r)]
                for r, b in cells_
            ]
            wrapped = sum(row[c] > 1 for row in lines[1:] for c in nums)  # not the header's
            tall = sum(max(row) for row in lines) * (REPORT_NUMBER_WRAP if wrapped else 1.0)
            return (tall, wrapped, k), w

        return min(cost(k) for k in range(steps + 1))[1]

    def table(self, title: str, head: list[str], rows: list[list[str]], right_from: int,
              kinds: list[str] | None = None, under: list[Item] | None = None,
              grow: int = 0, after: list[Item] | None = None):  # fmt: skip
        """A table under heading title, with under (a caption) between the heading and the header
        row, on every page it runs onto, and after (a note) under its last row: columns from
        right_from on are numbers, right-aligned; cells wrap within their column; rows of kind
        'group' or 'all' are bold; a table narrower than the page gives the spare width to column
        grow."""
        size, pad = SIZE["table"], TABLE_PAD
        n = len(head)
        kinds = kinds or ["row"] * len(rows)
        cells_ = [(head, True)] + [(r, k in ("group", "all")) for r, k in zip(rows, kinds)]
        nat = [
            max(self.f.width(str(r[c]), size, bold=b) for r, b in cells_) + pad for c in range(n)
        ]
        # each column's longest word: a number column narrows no further, so no number is cut
        least = [
            max(self.f.width(w, size, bold=b) for r, b in cells_ for w in str(r[c]).split(" "))
            + pad
            for c in range(n)
        ]
        widths = list(nat)
        if sum(widths) > WIDTH:
            widths = self._fit(cells_, nat, least, right_from)
        else:
            widths[grow] += WIDTH - sum(widths)
        xs = [LEFT + sum(widths[:c]) for c in range(n)]
        lead = size * LEAD

        def cells(row, bold=False):
            return [
                self.f.wrap(str(v), widths[c] - pad, size, bold=bold) for c, v in enumerate(row)
            ]

        def row_item(row, bold=False, header=False):
            wrapped = cells(row, bold or header)
            h = max(len(x) for x in wrapped) * lead + 3

            def draw(ax, top):
                for c, ls in enumerate(wrapped):
                    for i, s in enumerate(ls):
                        base = top - size - 1 - i * lead
                        color = INK["fg2"] if header else None
                        if c >= right_from:
                            put_text(
                                ax,
                                xs[c] + widths[c] - pad / 2,
                                base,
                                s,
                                size,
                                color,
                                ha="right",
                                bold=bold or header,
                            )
                        else:
                            put_text(
                                ax,
                                xs[c] + (0 if c == 0 else pad / 2),
                                base,
                                s,
                                size,
                                color,
                                bold=bold or header,
                            )
                rule = INK["line"] if header else INK["grid"]
                put_line(ax, [LEFT, RIGHT], [top - h + 0.5, top - h + 0.5], rule, 0.5)

            return Item(h, draw)

        header = row_item(head, header=True)
        body = [row_item(r, bold=k in ("group", "all")) for r, k in zip(rows, kinds)]
        cap = under or []
        self.flow.section(
            [*self.heading(title), *cap, header],
            [*body, *(after or [])],
            again=lambda: [*self.heading(f"{title} (continued)"), *cap, header],
        )

    # -- the cover --

    def contents(self, entries: list[tuple[str, Callable[[], str]]]) -> list[Item]:
        """Each comparison's title and first page, in one column for a few, else in two or three
        (down the first, then the next), so they sit on page 1 under the title."""
        n = len(entries)
        cols = 1 if n <= 3 else 2 if n <= 20 else 3
        size, lead = SIZE["body"], SIZE["body"] * LEAD
        col_w = (WIDTH - KV_SEP * (cols - 1)) / cols
        num_w = self.f.width("000", size) + 8
        per = -(-n // cols)
        rows = []
        for r in range(per):
            cells = []
            for c in range(cols):
                if c * per + r < n:
                    text, page = entries[c * per + r]
                    x = LEFT + c * (col_w + KV_SEP)
                    cells.append((x, self.f.wrap(text, col_w - num_w, size), page))

            def draw(ax, top, cells=cells):
                for x, ls, page in cells:
                    for i, s in enumerate(ls):
                        put_text(ax, x, top - size - i * lead, s, size)
                    put_text(ax, x + col_w, top - size, page(), size, INK["fg2"], ha="right")

            rows.append(Item(max(len(ls) for _, ls, _ in cells) * lead + 1, draw))
        return rows

    def cover(self, rep: dict, contents: list[tuple[str, Callable[[], str]]]) -> None:
        """The title and its lines, the contents when there are two comparisons or more, then
        the run, how the numbers are made, its files, its gate and its settings. A cover that runs
        onto more pages may start one at a section instead, the section that leaves the cover's
        emptiest page fullest without adding a page (the sections as they fall when none does
        better), so a few rows of the settings don't sit alone on a page."""
        c = rep["cover"]
        first = len(self.flow.pages)

        def head() -> None:
            for item in self.lines(c["title"], SIZE["title"], bold=True):
                self.flow.put(item)
            self.flow.put(gap(2))
            for line in c["lines"]:
                for item in self.lines(line, SIZE["body"], INK["fg2"]):
                    self.flow.put(item)
            if len(contents) > 1:
                self.flow.section(
                    self.heading("Contents"),
                    self.contents(contents),
                    lambda: self.heading("Contents (continued)"),
                )

        settings = "Settings that shaped the clusters"
        sections = [
            lambda: self.flow.section(
                self.heading("Run"), self.kv(c["run"]), lambda: self.heading("Run (continued)")
            ),
            lambda: self.flow.section(
                self.heading("How the numbers are made"), self.lines(c["method"], SIZE["body"])
            ),
            lambda: self.table(
                "Files", c["files"]["head"], c["files"]["rows"], right_from=3, grow=1
            ),
            lambda: self.flow.section(self.heading("Gate"), self.kv(c["gate"])),
            lambda: self.flow.section(
                self.heading(settings),
                self.kv(c["settings"]),
                lambda: self.heading(f"{settings} (continued)"),
            ),
        ]

        def lay(brk: int | None) -> list[float]:
            """The cover laid out with a new page before section brk (None: none), and how full
            each of its pages is."""
            del self.flow.pages[first:]
            self.flow.running = None
            self.flow.page()
            head()
            for j, section in enumerate(sections):
                if j == brk and self.flow.y < self.flow.top:
                    self.flow.more()
                section()
            return [filled(page) for page in self.flow.pages[first:]]

        natural = lay(None)
        if len(natural) > 1:
            # a break before the run would leave the title alone on page 1 without the contents
            tries = {None: natural} | {
                j: lay(j) for j in range(0 if len(contents) > 1 else 1, len(sections))
            }
            best = max(
                tries, key=lambda j: (len(tries[j]) <= len(natural), min(tries[j]), j is None)
            )
            lay(best)

    # -- a comparison --

    def sides(self, cmp: dict) -> list[Item]:
        size, lead = SIZE["body"], SIZE["body"] * LEAD
        out = []
        for key in ("a", "b"):
            s = cmp["sides"][key]
            ls = self.f.wrap(s["line"], WIDTH - 32, size)

            def draw(ax, top, key=key, ls=ls):
                y = top - size
                if key == "a":
                    put_rect(
                        ax,
                        LEFT,
                        y - 1,
                        12,
                        8.5,
                        fill(cmp["colors"]["a"]),
                        edge(cmp["colors"]["a"]),
                        1.0,
                    )
                else:
                    put_rect(ax, LEFT, y - 1, 12, 8.5, "none", INK["fg3"], 1.0)
                put_text(ax, LEFT + 17, y, key.upper(), size, bold=True)
                for i, s_ in enumerate(ls):
                    put_text(ax, LEFT + 30, y - i * lead, s_, size)

            out.append(Item(len(ls) * lead + 4, draw))
        return out

    def key(self, cmp: dict) -> list[Item]:
        """Which box is which, with each side's exact cells and sampled cells, as the box plots
        tab's key names a cluster and the rest with their cells: on one line when both fit, else
        a line (or more) each."""
        size, lead = SIZE["small"], SIZE["small"] * LEAD
        sw, sep = 20.0, 18.0  # a swatch with its gap to the text; the space between the sides
        text = {k: f"{k.upper()}: {cmp['sides'][k]['key']}" for k in ("a", "b")}
        a_face, a_edge = fill(cmp["colors"]["a"]), edge(cmp["colors"]["a"])

        def swatch(ax, x, y, k):
            if k == "a":
                put_rect(ax, x, y - 1, 16, 7, a_face, a_edge, 1.0)
            else:
                put_rect(ax, x, y - 1, 16, 7, "none", INK["fg3"], 1.0)

        if sum(sw + self.f.width(t, size) for t in text.values()) + sep <= WIDTH:

            def one(ax, top):
                x, y = LEFT, top - size
                for k in ("a", "b"):
                    swatch(ax, x, y, k)
                    put_text(ax, x + sw, y, text[k], size, INK["fg2"])
                    x += sw + self.f.width(text[k], size) + sep

            return [Item(lead + 6, one)]
        out = []
        for k in ("a", "b"):
            ls = self.f.wrap(text[k], WIDTH - sw, size)

            def each(ax, top, k=k, ls=ls):
                y = top - size
                swatch(ax, LEFT, y, k)
                for i, s in enumerate(ls):
                    put_text(ax, LEFT + sw, y - i * lead, s, size, INK["fg2"])

            out.append(Item(len(ls) * lead + 3, each))
        return [*out, gap(3)]

    def markers(self, cmp: dict) -> None:
        from matplotlib.ticker import MaxNLocator

        ms = cmp["markers"]
        size, mono = SIZE["small"], SIZE["pair"]
        col_head = "Median [Q1, Q3]"
        col_w = max([self.f.width(col_head, mono, True)]
                    + [self.f.width(t, mono, True) for m in ms for t in (m["a_text"], m["b_text"]) if t]) + 6  # fmt: skip
        label_w = min(max(self.f.width(m["tick"], size) for m in ms) + 6, 150.0)
        x0, x1 = LEFT + label_w + 4, RIGHT - col_w - 6
        lo, hi = cmp["x_range"]
        pad = (hi - lo) * 0.04 or 1.0
        lo, hi = lo - pad, hi + pad
        ticks = [t for t in MaxNLocator(nbins=6).tick_values(lo, hi) if lo <= t <= hi]

        def X(v):
            return x0 + (v - lo) / (hi - lo) * (x1 - x0)

        def axis(ax, top):
            base = top - 12
            for t in ticks:
                put_text(ax, X(t), base, fmt_num(float(t)), SIZE["small"], INK["fg3"], ha="center")
            put_text(ax, RIGHT, base, col_head, mono, INK["fg2"], ha="right", mono=True)
            put_line(ax, [x0, x1], [top - 16, top - 16], INK["line"], 0.6)

        header = Item(18, axis)
        a_face, a_edge = fill(cmp["colors"]["a"]), edge(cmp["colors"]["a"])

        def one_box(ax, s, yc, face, edge_, lw, mlw):
            half = PAIR_HALF * PAIR
            put_line(ax, [X(s["lo"]), X(s["q1"])], [yc, yc], edge_, 0.8)
            put_line(ax, [X(s["q3"]), X(s["hi"])], [yc, yc], edge_, 0.8)
            for v in (s["lo"], s["hi"]):
                put_line(ax, [X(v), X(v)], [yc - half / 2, yc + half / 2], edge_, 0.8)
            put_rect(ax, X(s["q1"]), yc - half, X(s["q3"]) - X(s["q1"]), 2 * half, face, edge_, lw)
            put_line(ax, [X(s["median"])] * 2, [yc - half, yc + half], edge_, mlw)

        rows = []
        for m in ms:

            def draw(ax, top, m=m):
                yc = top - PAIR / 2
                for t in ticks:
                    put_line(ax, [X(t), X(t)], [top, top - PAIR], INK["grid"], 0.5)
                tick = self.f.fit(m["tick"], label_w - 6, size)
                put_text(ax, x0 - 6, yc - size * 0.35, tick, size, ha="right")
                ya, yb = yc + PAIR_BOX * PAIR, yc - PAIR_BOX * PAIR
                ta, tb = yc + PAIR_TEXT * PAIR, yc - PAIR_TEXT * PAIR
                if m["a"]:
                    one_box(ax, m["a"], ya, a_face, a_edge, 1.0, 1.6)
                    put_text(
                        ax,
                        RIGHT,
                        ta - mono * 0.35,
                        m["a_text"],
                        mono,
                        INK["fg"],
                        ha="right",
                        mono=True,
                    )
                if m["b"]:
                    one_box(ax, m["b"], yb, "none", INK["fg3"], 1.1, 1.1)
                    put_text(
                        ax,
                        RIGHT,
                        tb - mono * 0.35,
                        m["b_text"],
                        mono,
                        INK["fg3"],
                        ha="right",
                        mono=True,
                    )

            rows.append(Item(PAIR, draw))
        title, key = "Markers: A and B", self.key(cmp)
        self.flow.section(
            [*self.heading(title), *key, header],
            rows,
            again=lambda: [*self.heading(f"{title} (continued)"), *key, header],
            most=REPORT_MARKERS_PER_PAGE,
        )

    def bars(self, cmp: dict) -> None:
        size = SIZE["small"]
        half = (WIDTH - 16) / 2
        bs = cmp["bars"]
        label_w = min(max(self.f.width(b["label"], size) for b in bs) + 6, half * 0.42)
        text_w = max(self.f.width(t, size) for b in bs for t in (b["a_text"], b["b_text"])) + 6
        # one scale for every bar of A and of B, as the box plots tab draws its bars
        scale = max([b[k] for b in bs for k in ("a", "b")] + [1.0])
        a_face, a_edge = fill(cmp["colors"]["a"]), edge(cmp["colors"]["a"])

        def heads(ax, top):
            put_text(ax, LEFT, top - size - 1, "A: cells per file", size, INK["fg2"], bold=True)
            put_text(
                ax,
                LEFT + half + 16,
                top - size - 1,
                "B: cells per file",
                size,
                INK["fg2"],
                bold=True,
            )

        header = Item(size * LEAD + 4, heads)
        rows = []
        for b in bs:

            def draw(ax, top, b=b):
                yc = top - BAR / 2
                for i, k in enumerate(("a", "b")):
                    x = LEFT + i * (half + 16)
                    put_text(
                        ax, x, yc - size * 0.35, self.f.fit(b["label"], label_w - 6, size), size
                    )
                    span = half - label_w - text_w
                    length = span * b[k] / scale
                    y0 = yc - BAR_H / 2
                    if k == "a":
                        put_rect(ax, x + label_w, y0, length, BAR_H, a_face, a_edge, 0.8)
                    else:
                        put_rect(ax, x + label_w, y0, length, BAR_H, "none", INK["fg3"], 0.9)
                    put_text(
                        ax,
                        x + label_w + length + 4,
                        yc - size * 0.35,
                        b[f"{k}_text"],
                        size,
                        INK["fg2"],
                    )

            rows.append(Item(BAR, draw))
        title = "Cells per file"
        shared = self.lines("A's and B's bars share one scale.", size, INK["fg2"])
        self.flow.section(
            [*self.heading(title), *shared, header],
            rows,
            again=lambda: [*self.heading(f"{title} (continued)"), header],
        )

    def comparison(self, i: int, n: int, cmp: dict) -> None:
        """From a new page: the title and sides, the markers chart and its notes, then the cells
        per file and the numbers, each flowing on from the last; every page the comparison runs
        onto starts with its title marked continued."""

        def h1(cont: bool = False):
            text = f"Comparison {i + 1} of {n}: {cmp['title']}" + (" (continued)" if cont else "")
            return self.lines(text, SIZE["h1"], bold=True)

        self.flow.running = None
        self.flow.page()
        for item in [*h1(), gap(4), *self.sides(cmp)]:
            self.flow.put(item)
        self.flow.running = lambda: [*h1(True), gap(4)]
        # with no box on either side there is nothing to chart (x_range is None) and no number to
        # give: the notes say why, and the cells per file follow as always
        boxes = cmp["x_range"] is not None
        if boxes:
            self.markers(cmp)
        notes = [x for note in cmp["notes"] for x in self.lines(note, SIZE["small"], INK["fg2"])]
        if notes:
            self.flow.section([gap(4)], notes)
        self.bars(cmp)
        t = cmp["table"]
        note = "On the All files row, each % is of the run."
        self.table(
            "Cells per file: the numbers",
            t["head"],
            t["rows"],
            2 if "Group" in t["head"] else 1,
            t["kinds"],
            after=self.lines(note, SIZE["small"], INK["fg2"]),
        )
        if boxes:
            nb = cmp["numbers"]
            under = self.lines(cmp["summary"], SIZE["body"])
            self.table("Numbers", nb["head"], nb["rows"], 1, under=under)


# ---- the document ----------------------------------------------------------------------------


def footer_text(rep: dict, page: int, pages: int) -> str:
    title = rep["title"] or ""
    if len(title) > REPORT_FOOTER_TITLE_MAX:
        title = title[: REPORT_FOOTER_TITLE_MAX - 1] + "…"
    parts = [
        f"Run {rep['run_id']}",
        title,
        f"Report {rep['id']}",
        rep["created_text"],
        f"Page {page} of {pages}",
    ]
    return " · ".join(p for p in parts if p)


def lay_out(rep: dict, on_laid: Callable[[int, int], None] | None = None) -> tuple[list, list]:
    """Every page of rep's PDF, each a list of (top, Item), and the contents, [[title, first
    page], ...] of each comparison, before any page is drawn; on_laid(i, n) runs after comparison
    i of n is laid out. The contents are printed under the title when there are two or more."""
    import matplotlib

    with matplotlib.rc_context(RC):
        b = Builder(Fonts())
        starts: dict[int, int] = {}
        contents = [
            (f"{i + 1}. {c['title']}", lambda i=i: str(starts[i]))
            for i, c in enumerate(rep["comparisons"])
        ]  # fmt: skip
        b.cover(rep, contents)
        n = len(rep["comparisons"])
        for i, cmp in enumerate(rep["comparisons"]):
            starts[i] = len(b.flow.pages) + 1
            b.comparison(i, n, cmp)
            if on_laid:
                on_laid(i, n)
    return b.flow.pages, [[t, starts[i]] for i, (t, _) in enumerate(contents)]


def draw(rep: dict, path: Path, meta: dict, on_page: Callable[[int, int], None],
         on_laid: Callable[[int, int], None] | None = None) -> dict:  # fmt: skip
    """Writes the PDF of rep to path. Every page is laid out before any is drawn (lay_out, which
    calls on_laid), and on_page(k, n) runs after page k of n is written (the job's progress and
    cancel check, so a long layout moves the bar and can be stopped before a page is written).
    Returns {"pages", "contents": [[title, page], ...]}."""
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    pages, contents = lay_out(rep, on_laid)
    with matplotlib.rc_context(RC):
        when = datetime.fromisoformat(rep["created"])
        info = {**meta, "CreationDate": when, "ModDate": when}
        with PdfPages(path, metadata=info) as pdf:
            for k, page in enumerate(pages):
                fig = Figure(figsize=REPORT_PAGE_IN)
                try:
                    ax = fig.add_axes((0, 0, 1, 1))
                    ax.set_xlim(0, W)
                    ax.set_ylim(0, H)
                    ax.set_axis_off()
                    for top, item in page:
                        item.draw(ax, top)
                    put_text(
                        ax,
                        LEFT,
                        M * 0.55,
                        footer_text(rep, k + 1, len(pages)),
                        SIZE["foot"],
                        INK["fg3"],
                    )
                    pdf.savefig(fig)
                finally:
                    fig.clear()
                on_page(k, len(pages))
    return {"pages": len(pages), "contents": contents}
