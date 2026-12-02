"""The page geometry, fonts, colours and flow of a report's PDF (pdf.py draws with them): text
widths from the embedded DejaVu fonts for wrapping and fitting, the A side's fill and darkened
edge, and Flow, which places items down the pages and continues a section on the next one with
its heading and header row repeated. matplotlib is imported inside the functions that need it, so
importing this module loads none of it."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass, replace

from dnapp.core.config import (
    REPORT_EDGE_LUMINANCE,
    REPORT_FILL_ALPHA,
    REPORT_FONT,
    REPORT_INK,
    REPORT_KEEP_ROWS,
    REPORT_KEEP_WHOLE,
    REPORT_MARGIN_IN,
    REPORT_MONO,
    REPORT_PAGE_IN,
)

INK = REPORT_INK
W, H = REPORT_PAGE_IN[0] * 72, REPORT_PAGE_IN[1] * 72
M = REPORT_MARGIN_IN * 72
LEFT, RIGHT, TOP, BOTTOM = M, W - M, H - M, M + 14
WIDTH = RIGHT - LEFT
SIZE = {"title": 17.0, "h1": 12.5, "h2": 9.5, "body": 8.5, "small": 7.5, "table": 7.2, "foot": 7.0,
        "pair": 7.0}  # fmt: skip
LEAD = 1.32  # a line's height over its font size
TABLE_PAD = 6.0  # the space between a table's columns
KV_SEP = 18.0  # between the columns of the contents, and of terms and values in two columns
KV_TERM_2 = 92.0  # a term's width when terms and values sit in two columns
PAIR = 16.0  # a marker's row in the markers chart: A's box and label above, B's below
# from the row's middle, as fractions of PAIR: each box's centre and half height, and each
# median [Q1, Q3] label's centre, so the two SIZE["pair"] labels of a row stay apart
PAIR_BOX, PAIR_HALF, PAIR_TEXT = 0.18, 0.13, 0.25
BAR = 12.0  # a file's row in the cells-per-file bars
BAR_H = 7.2  # a bar's thickness in that row
RC = {
    "pdf.fonttype": 42,
    "pdf.compression": 6,
    "font.family": "sans-serif",
    "font.sans-serif": [REPORT_FONT],
    "font.monospace": [REPORT_MONO],
    "text.parse_math": False,
    "text.usetex": False,
    "axes.unicode_minus": False,
    "path.simplify": False,
}


# ---- text measures --------------------------------------------------------------------------


class Fonts:
    """Text widths in points from the fonts the PDF embeds, for wrapping and column widths."""

    def __init__(self):
        from matplotlib.font_manager import FontProperties, findfont, get_font

        def font(family: str, weight: str = "normal"):
            return get_font(findfont(FontProperties(family=family, weight=weight)))

        self.faces = {
            (False, False): font(REPORT_FONT),
            (False, True): font(REPORT_FONT, "bold"),
            (True, False): font(REPORT_MONO),
        }
        self.width = functools.lru_cache(maxsize=65536)(self._width)

    def _width(self, s: str, size: float, mono: bool = False, bold: bool = False) -> float:
        face = self.faces[(mono, bold and not mono)]
        face.set_size(size, 72)
        face.set_text(s, 0.0)
        return face.get_width_height()[0] / 64.0

    def wrap(self, text: str, width: float, size: float, mono=False, bold=False) -> list[str]:
        """Greedy lines of text no wider than width; a word wider than width breaks after its last
        hyphen that fits and leaves three characters or more ('(FJComp-PE-' then 'Dazzle594-A)',
        not a lone 'A)'), else is cut."""
        lines, cur = [], ""
        for word in str(text).split(" "):
            cand = f"{cur} {word}" if cur else word
            if self.width(cand, size, mono, bold) <= width:
                cur = cand
                continue
            if cur:
                lines.append(cur)
            while len(word) > 1 and self.width(word, size, mono, bold) > width:
                cut = len(word) - 1
                while cut > 1 and self.width(word[:cut], size, mono, bold) > width:
                    cut -= 1
                dash = word.rfind("-", 0, min(cut, len(word) - 3))  # leaves 3 characters or more
                if dash > 0:  # not a leading minus sign
                    cut = dash + 1
                lines.append(word[:cut])
                word = word[cut:]
            cur = word
        lines.append(cur)
        return lines

    def fit(self, text: str, width: float, size: float, mono=False) -> str:
        """text, cut with an ellipsis until it is no wider than width."""
        if self.width(text, size, mono) <= width:
            return text
        while len(text) > 1 and self.width(text + "…", size, mono) > width:
            text = text[:-1]
        return text + "…"


# ---- colours --------------------------------------------------------------------------------


def _rgb(hex_: str | None) -> tuple[float, float, float]:
    h = (hex_ or INK["fg2"]).lstrip("#")
    try:
        return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return _rgb(INK["fg2"])


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _srgb(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def edge(hex_: str | None) -> tuple[float, float, float]:
    """A side's colour darkened until its relative luminance is at most REPORT_EDGE_LUMINANCE, so
    a pale cluster colour still draws a dark outline, in greyscale too."""
    lin = [_lin(c) for c in _rgb(hex_)]
    lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    if lum <= REPORT_EDGE_LUMINANCE:
        return _rgb(hex_)
    k = REPORT_EDGE_LUMINANCE / lum
    return tuple(_srgb(c * k) for c in lin)  # type: ignore[return-value]


def fill(hex_: str | None) -> tuple[float, float, float, float]:
    return (*_rgb(hex_), REPORT_FILL_ALPHA)


# ---- the flow of items down the pages --------------------------------------------------------


@dataclass
class Item:
    """One piece of a page, h points tall, drawn by draw(ax, top). A head item (a heading, a
    caption, a table's header row) is never the last on a page."""

    h: float
    draw: Callable
    head: bool = False


def noop(ax, top):
    return None


def gap(h: float) -> Item:
    return Item(h, noop)


def heads(items: list[Item]) -> list[Item]:
    return [replace(i, head=True) for i in items]


class Flow:
    """Places items down the pages. A section's head (its heading, a caption, a table's header
    row) stays with its first REPORT_KEEP_ROWS rows, and a section of at most REPORT_KEEP_WHOLE
    rows stays whole: either moves to the next page when it doesn't fit. Rows that don't fit go
    on to pages that start with the running head (the comparison's title marked "continued", when
    set) and repeat again() (the section's heading marked "continued" and its header row), at
    most most rows a page; the last two pages of a split share its rows so they end near the same
    height (_share), so a split never leaves a few rows alone on a page or a page mostly empty."""

    def __init__(self):
        self.pages: list[list[tuple[float, Item]]] = []
        self.y = BOTTOM
        self.top = TOP  # where the page's own items start, under its running head
        self.running: Callable[[], list[Item]] | None = None

    def page(self) -> None:
        """A new page with nothing on it, as the cover and each comparison start."""
        self.pages.append([])
        self.y = self.top = TOP

    def more(self) -> None:
        """A new page that carries on from the last one: its running head first."""
        self.page()
        for i in heads(self.running()) if self.running else []:
            self.put(i)
        self.top = self.y

    def put(self, item: Item) -> None:
        self.pages[-1].append((self.y, item))
        self.y -= item.h

    def section(self, head: list[Item], rows: list[Item], again=None, most: int | None = None):
        def again_():
            return heads(again()) if again else []

        head = heads(head)
        keep = rows if len(rows) <= REPORT_KEEP_WHOLE else rows[:REPORT_KEEP_ROWS]
        need = sum(i.h for i in head) + sum(r.h for r in keep)
        if not self.pages or (need > self.y - BOTTOM and self.y < self.top):
            self.more()
        # the rows of each page, then the last two pages' shared out
        run_h = sum(i.h for i in self.running()) if self.running else 0.0
        room = TOP - run_h - sum(i.h for i in again_()) - BOTTOM  # a page that carries on
        chunks: list[list[Item]] = [[]]
        y = self.y - sum(i.h for i in head)
        first = TOP - y  # what the first chunk's page holds above its rows
        for r in rows:
            if chunks[-1] and (r.h > y - BOTTOM or (most is not None and len(chunks[-1]) >= most)):
                chunks.append([])
                y = BOTTOM + room
            chunks[-1].append(r)
            y -= r.h
        _share(chunks, room, most, first if len(chunks) == 2 else TOP - BOTTOM - room)
        for i in head:
            self.put(i)
        for k, chunk in enumerate(chunks):
            if k:
                self.more()
                for i in again_():
                    self.put(i)
            for r in chunk:
                self.put(r)


def filled(page: list[tuple[float, Item]]) -> float:
    """How full a laid-out page is: from the top of its items to the foot of its lowest one, over
    the height the page gives them."""
    return (TOP - min(top - it.h for top, it in page)) / (TOP - BOTTOM)


def _share(chunks: list[list[Item]], room: float, most: int | None, above: float = 0.0) -> None:
    """Moves rows from the second last page to the last until the two pages end as near the same
    height as they can, as far as the last's room and most allow and the page before keeps
    REPORT_KEEP_ROWS. above is what the second last page holds over its rows; the last holds the
    running head and the heading again, all the room leaves. So two pages that hold only the
    section share its rows evenly, and one under a tall section above it gives more of its rows
    to the next: neither page is left mostly empty."""
    if len(chunks) < 2:
        return
    prev, last = chunks[-2], chunks[-1]
    over = TOP - BOTTOM - room  # the running head and the heading again, on the last page

    def gap(take: int) -> float:
        kept, moved = prev[: len(prev) - take], prev[len(prev) - take :] + last
        return abs(above + sum(r.h for r in kept) - over - sum(r.h for r in moved))

    best = 0
    for take in range(1, len(prev) - REPORT_KEEP_ROWS + 1):
        moved = prev[-take:] + last
        if sum(r.h for r in moved) > room or (most is not None and len(moved) > most):
            break
        if gap(take) < gap(best):
            best = take
    if best:
        chunks[-2], chunks[-1] = prev[:-best], prev[-best:] + last


# ---- drawing primitives ----------------------------------------------------------------------


def put_text(ax, x, base, s, size, color=None, ha="left", mono=False, bold=False):
    ax.text(
        x, base, s, fontsize=size, color=color or INK["fg"], ha=ha, va="baseline",
        family=REPORT_MONO if mono else REPORT_FONT, fontweight="bold" if bold else "normal",
        clip_on=False,
    )  # fmt: skip


def put_line(ax, xs, ys, color, lw):
    from matplotlib.lines import Line2D

    ax.add_line(Line2D(xs, ys, color=color, linewidth=lw, solid_capstyle="butt"))


def put_rect(ax, x, y, w, h, face, edge_, lw):
    from matplotlib.patches import Rectangle

    ax.add_patch(Rectangle((x, y), w, h, facecolor=face, edgecolor=edge_, linewidth=lw))
