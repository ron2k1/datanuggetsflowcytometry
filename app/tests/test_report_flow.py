"""The report PDF's Flow (features/report/layout.py) on items of known heights: a section's head
stays with its first rows, a short section moves to the next page whole, a split repeats the
section's head and shares its last two pages' rows so they end near the same height (evenly,
where both hold only the section), a page that carries on starts with the running head, and no
item runs past the page's foot or leaves a heading at the bottom of one."""

from __future__ import annotations

import pytest

from dnapp.core.config import REPORT_KEEP_ROWS, REPORT_KEEP_WHOLE
from dnapp.features.report import layout
from dnapp.features.report.layout import Flow, Item

ROW = 10.0


class Tag:
    """A draw that names its item, so a test can say which item went where."""

    def __init__(self, name: str):
        self.name = name

    def __call__(self, ax, top):
        return None


def item(name: str, h: float = ROW) -> Item:
    return Item(h, Tag(name))


def rows(n: int) -> list[Item]:
    return [item(f"r{i}") for i in range(n)]


def names(flow: Flow) -> list[list[str]]:
    return [[it.draw.name for _, it in page] for page in flow.pages]


@pytest.fixture
def short(monkeypatch):
    """Pages with room for 100 points: ten rows."""
    monkeypatch.setattr(layout, "BOTTOM", layout.TOP - 100)


def test_a_heading_moves_on_with_its_first_rows(short):
    flow = Flow()
    flow.page()
    flow.put(item("above", 100 - (ROW + REPORT_KEEP_ROWS * ROW) + 1))  # a row short of room
    flow.section([item("head")], rows(20))
    first, second, *_ = names(flow)
    assert first == ["above"]
    assert second[:2] == ["head", "r0"]
    flow = Flow()
    flow.page()
    flow.put(item("above", 100 - (ROW + REPORT_KEEP_ROWS * ROW)))  # just room
    flow.section([item("head")], rows(20))
    assert names(flow)[0] == ["above", "head", *[f"r{i}" for i in range(REPORT_KEEP_ROWS)]]


def test_a_short_section_moves_on_whole(short):
    flow = Flow()
    flow.page()
    flow.put(item("above", 100 - ROW * (1 + REPORT_KEEP_WHOLE) + 1))
    flow.section([item("head")], rows(REPORT_KEEP_WHOLE))
    assert names(flow) == [["above"], ["head", *[f"r{i}" for i in range(REPORT_KEEP_WHOLE)]]]


def test_a_split_repeats_its_head_and_shares_its_last_two_pages(short):
    """Twelve rows under a heading on a page of ten: nine fit with the heading, which would leave
    three on the next page; the two pages take six each, the second under the heading again,
    below the running head."""
    flow = Flow()
    flow.running = lambda: [item("running", 5)]
    flow.page()
    flow.section([item("head")], rows(12), again=lambda: [item("again")])
    assert names(flow) == [
        ["head", *[f"r{i}" for i in range(6)]],
        ["running", "again", *[f"r{i}" for i in range(6, 12)]],
    ]


def test_a_split_under_a_tall_section_shares_its_pages_by_height(short):
    """A page half full before the heading, then seven rows: five fit there, which by count would
    share out four and three, leaving the next page under half full. Shared by height, the
    first page keeps three (as many as a heading needs) and both pages end over half full."""
    flow = Flow()
    flow.running = lambda: [item("running", 5)]
    flow.page()
    flow.put(item("above", 40))
    flow.section([item("head")], rows(7), again=lambda: [item("again")])
    assert names(flow) == [
        ["above", "head", "r0", "r1", "r2"],
        ["running", "again", "r3", "r4", "r5", "r6"],
    ]
    for page in flow.pages:
        low = min(top - it.h for top, it in page)
        assert (layout.TOP - low) / (layout.TOP - layout.BOTTOM) > 0.5


def test_most_rows_a_page_and_the_last_two_pages_shared():
    flow = Flow()
    flow.page()
    flow.section([item("head")], rows(25), again=lambda: [item("again")], most=10)
    counts = [sum(n[1:].isdigit() for n in page) for page in names(flow)]
    assert counts == [10, 8, 7]


def test_the_running_head_starts_only_the_pages_that_carry_on(short):
    flow = Flow()
    flow.running = lambda: [item("running", 5)]
    flow.page()
    flow.put(item("title"))
    flow.section([item("head")], rows(30), again=lambda: [item("again")])
    pages = names(flow)
    assert pages[0][0] == "title"
    assert all(page[:2] == ["running", "again"] for page in pages[1:])
    assert [n for page in pages for n in page if n[1:].isdigit()] == [f"r{i}" for i in range(30)]


def test_no_item_runs_past_the_foot_and_no_head_ends_a_page(short):
    flow = Flow()
    flow.running = lambda: [item("running", 5)]
    flow.page()
    for k, n in enumerate([3, 14, 1, 7, 22, 2, 9]):
        flow.section([item(f"h{k}"), item(f"cap{k}", 4)], rows(n), again=lambda: [item("again")])
    for page in flow.pages:
        assert page[0][0] <= layout.TOP
        assert all(top - it.h >= layout.BOTTOM - 1e-9 for top, it in page)
        assert not page[-1][1].head
