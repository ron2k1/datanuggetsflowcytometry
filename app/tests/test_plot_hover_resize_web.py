"""The plot's hover label after a resize (features/plot/view.js, R2.2), run in Node on the public
PBMC fixture r7 (cellkit.py): a resize moves the points under a still cursor, so the view clears
Plotly's label at once and again when the debounced redraw lands, cancels every hover until then
(plotly_beforehover answers false), and after it takes none until the cursor really moves: the
move the browser sends at the same place, when the page moves under a still cursor, keeps the
hold. In 3D a click takes the point whose label shows, so a hover held off takes no point. The
real browser (2D, 3D and Pairs at 1440x900 and 1920x1080, a resize to 1600 and back) is a
Playwright check at release, not a test here. The tests skip where Node isn't installed."""

from __future__ import annotations

import pytest

from cellkit import NODE, node_js

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")

# The plot tab of r7 in a stand-in body, with the chart host's Plotly handlers, the view's
# ResizeObserver callback, Fx.unhover's calls and each Plots.resize's promise recorded (a test
# settles them); fire(type, e) calls the host's own listeners, as the browser would.
VIEW = """
const handlers = {}, resizes = [];
let roCb = null, unhovers = 0;
Object.defineProperty(Fake.prototype, 'isConnected', { get() { return true; }, configurable: true });
Fake.prototype.on = function (type, f) { if (this.className === 'plot-div') handlers[type] = f; };
stub('ResizeObserver', class { constructor(f) { roCb = f; } observe() {} disconnect() {} });
window.Plotly.Fx = { unhover() { unhovers += 1; } };
window.Plotly.Plots = { resize: () => new Promise((ok, no) => { resizes.push({ ok, no }); }) };
(await import('./features/plot/index.js')).mount();
const body = new Fake('div');
views.viewFor('plot').render(body, 'plot:r7', { setStatus() {}, refreshStatus() {}, setKeys() {} });
await settle(() => roCb && handlers.plotly_beforehover);
const plotDiv = byClass(body, 'plot-div')[0];
const fire = (type, e) => (plotDiv.ls[type] || []).forEach(f => f(e));
const at = (x, y) => ({ clientX: x, clientY: y, button: 0 });
const held = () => plotDiv.classList.contains('pv-stale');
const before = () => handlers.plotly_beforehover();
const tick = async () => { for (let i = 0; i < 3; i++) await new Promise(ok => setTimeout(ok, 0)); };
const cards = () => byClass(body, 'pc-title').length;
// A 3D click: hover on the point, press and release without moving.
const click3 = (x, y) => { handlers.plotly_hover({ points: [{ curveNumber: 1, pointNumber: 0 }] });
  fire('pointerdown', at(x, y)); fire('pointerup', at(x, y)); return cards(); };
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory)


def test_a_resize_clears_the_label_and_holds_the_hover_until_the_cursor_moves(js):
    got = js(
        VIEW + "const out = { idle: before() };"
        " fire('pointermove', at(100, 100)); const u0 = unhovers; roCb();"
        " out.sizing = { before: before(), held: held(), unhovers: unhovers - u0, resizes: resizes.length };"
        " fire('pointermove', at(120, 100));"
        " out.movedWhileSizing = { before: before(), held: held() };"
        " resizes[0].ok(); await tick();"
        " out.landed = { before: before(), held: held(), unhovers: unhovers - u0 };"
        " fire('pointermove', at(120, 100));"
        " out.samePlace = { before: before(), held: held() };"
        " fire('pointermove', at(121, 100));"
        " out.moved = { before: before(), held: held() };"
        " return out;"
    )
    assert got["idle"] is True
    # at once: the label cleared, every hover cancelled, one redraw asked for
    assert got["sizing"] == {"before": False, "held": True, "unhovers": 1, "resizes": 1}
    assert got["movedWhileSizing"] == {"before": False, "held": True}
    # the redraw lands: the label cleared again, still no hover with the cursor where it was
    assert got["landed"] == {"before": False, "held": True, "unhovers": 2}
    assert got["samePlace"] == {"before": False, "held": True}
    assert got["moved"] == {"before": True, "held": False}


def test_overlapping_resizes_a_hidden_plot_and_a_cursor_off_the_plot(js):
    """Two resizes in flight: the first's redraw landing ends nothing, the last's does; a hidden
    plot's resize rejects, and that ends it too. A move while sizing never ends the hold, and the
    hold follows it, so the browser's move at that place after the redraw keeps it. With the
    cursor off the plot when a resize began, its first move on the plot ends the hold."""
    got = js(
        VIEW + "fire('pointermove', at(10, 10)); const u0 = unhovers;"
        " roCb(); roCb(); resizes[0].ok(); await tick();"
        " const first = { before: before(), unhovers: unhovers - u0 };"
        " fire('pointermove', at(50, 60)); const early = held();"
        " resizes[1].no(new Error('hidden')); await tick();"
        " const last = { unhovers: unhovers - u0, held: held() };"
        " fire('pointermove', at(50, 60)); const same = { before: before(), held: held() };"
        " fire('pointermove', at(51, 60)); const moved = held();"
        " fire('pointerleave', {}); roCb(); resizes.at(-1).ok(); await tick();"
        " const off = held(); fire('pointermove', at(300, 200));"
        " return { first, early, last, same, moved, off, on: { before: before(), held: held() } };"
    )
    # two at once, none from the first's landing
    assert got["first"] == {"before": False, "unhovers": 2}
    assert got["early"] is True
    assert got["last"] == {"unhovers": 3, "held": True}
    assert got["same"] == {"before": False, "held": True}
    assert got["moved"] is False
    assert got["off"] is True
    assert got["on"] == {"before": True, "held": False}


def test_in_3d_a_held_hover_takes_no_point(js):
    """3D takes the point whose label shows on a release that has not moved: while the resize is
    in flight, and after it until the cursor moves, a hover there leaves no point to take."""
    got = js(
        VIEW
        + "const insp = byTag(body, 'aside').find(a => a.attrs['aria-label'] === 'Plot controls');"
        " const views3 = find(insp, k => k.attrs['aria-label'] === 'View')[0];"
        " const n = plotly.length; byTag(views3, 'button').find(b => b.textContent === '3D').ls.click[0]();"
        " await settle(() => plotly.length > n); await tick();"
        " fire('pointermove', at(200, 200)); roCb();"
        " const sizing = click3(200, 200);"
        " resizes.at(-1).ok(); await tick();"
        " fire('pointermove', at(200, 200)); const still = click3(200, 200);"
        " fire('pointermove', at(204, 200)); const moved = click3(204, 200);"
        " return { sizing, still, moved, view: plotly.at(-1).layout.scene ? '3d' : 'other' };"
    )
    assert got["view"] == "3d"
    assert (got["sizing"], got["still"]) == (0, 0)
    assert got["moved"] == 1  # after a real move the same click takes the point
