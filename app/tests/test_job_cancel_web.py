"""A job page's Cancel job (docs/releases.md, 0.1.0a10), run in Node on the page harness of
test_datasets_page_web with the jobs feature real. A running job stops only at its next check, so
from the click until the poll sees the job end its page says Cancelling…, and its button stays off,
points to that line, and keeps the keyboard focus: a redraw for new progress leaves the very same
button in place. A second click sends nothing, and a cancel that fails brings the button back.
POST /jobs/{jid}/cancel and GET /jobs/{jid} are stand-ins that answer from `server`, the job as
the server holds it."""

from __future__ import annotations

import pytest

import test_datasets_page_web as harness

pytestmark = pytest.mark.skipif(harness.NODE is None, reason="node isn't installed")

STOPPING = "Cancelling: the job stops when its current step ends."

# A running job j99 the page polls, its tab open, and look(): the badge, the line above the bar,
# and the Cancel button as [its label, aria-disabled, disabled, whether it holds the focus, the id
# of what describes it].
OPEN = (
    "const job = { id: 'j99', kind: 'flow', status: 'running', progress: 0.25, stage: 'nuggets',"
    "  message: 'Nuggets: one file at a time', log_tail: [], created: '2026-12-15T00:00:00Z',"
    "  started: '2026-12-15T00:00:00Z', finished: null, run_id: null, gate_id: null, error: null };"
    " let server = { ...job };"
    " api.job = async () => ({ ...server });"
    " S.ws.jobs.push({ ...job });"
    " emit(EV.openTab, { key: 'job:j99' }); await tick();"
    " const ed = $('#editor');"
    " const label = b => (b.innerHTML.includes('Cancelling…') ? 'Cancelling…' : b.innerHTML.includes('Cancel job') ? 'Cancel job' : b.innerHTML);"
    " const look = () => { const b = ed.find('danger'); return [ed.find('badge').textContent, ed.find('job-live-row').textContent,"
    "   b ? [label(b), b.getAttribute('aria-disabled'), b.disabled, document.activeElement === b, b.getAttribute('aria-describedby')] : null]; };"
    " const said = () => S.activity.map(a => a.msg).filter(m => m.includes('j99'));"
)


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    return harness.build_page(tmp_path_factory.mktemp("web"), (*harness.REAL, "jobs"))


def test_cancelling_holds_until_the_poll_sees_the_job_end(page):
    """The click's own redraw puts Cancelling…, off, in the button's place, with the focus on it;
    a second click, a progress redraw and the server's answer (the job still running, the cancel
    pending) all leave it so. Once the poll gets the job cancelled, the button is gone."""
    got = page(
        OPEN + " let sent = 0, answer; const held = new Promise(ok => { answer = ok; });"
        " api.cancelJob = async () => { sent += 1; await held; return { ...server }; };"
        " ed.find('danger').focus(); const before = look();"
        " ed.find('danger').click(); const clicked = look(); const off = ed.find('danger');"
        " const byId = (n, v) => (n.getAttribute?.('id') === v ? n : (n.kids || []).map(k => byId(k, v)).find(Boolean) || null);"
        " const says = byId(ed, off.getAttribute('aria-describedby'))?.textContent;"
        " ed.find('danger').click(); const twice = look();"
        " S.ws.jobs.find(j => j.id === 'j99').progress = 0.5; emit(EV.jobsChange, { changed: true });"
        " const redrawn = look(); const kept = ed.find('danger') === off;"
        " answer(); await tick(); await tick(); const answered = look();"
        " const still = ed.find('danger') === off;"
        " server = { ...server, status: 'cancelled', progress: 0.5, finished: '2026-12-15T00:01:00Z' };"
        " for (let i = 0; i < 400 && look()[0] !== 'cancelled'; i++) await new Promise(ok => setTimeout(ok, 10));"
        " return { before, clicked, twice, redrawn, answered, ended: look(), sent, said: said(), says, kept, still };"
    )
    assert got["before"][0] == "running"
    assert STOPPING not in got["before"][1]
    assert got["before"][2] == ["Cancel job", None, False, True, None]
    stopping = ["Cancelling…", "true", False, True, "job-j99-stage"]
    for when in ("clicked", "twice", "redrawn", "answered"):
        badge, line, button = got[when]
        assert (when, badge, button) == (when, "running", stopping)
        assert STOPPING in line, when
    assert got["says"] == STOPPING
    # the progress redraw and the server's answer change nothing about the button: same node
    assert (got["kept"], got["still"]) == (True, True)
    assert got["sent"] == 1
    badge, line, button = got["ended"]
    assert (badge, button) == ("cancelled", None)
    assert STOPPING not in line
    assert got["said"] == ["Cancel sent for job j99", "Job j99 cancelled"]


def test_a_cancel_that_fails_brings_the_button_back(page):
    """A failed POST, here the route's one error (the server no longer has the job), takes the
    job off the cancelling list: Cancel job comes back on, still holding the focus, and the
    server's message is the toast."""
    why = "No job with that id."
    got = page(
        OPEN + " const { ApiError } = await import('./shared/api/errors.js');"
        " api.cancelJob = async () => { await tick();"
        f"   throw new ApiError(404, {{ error: {{ code: 'not_found', message: {why!r}, param: null }} }}); }};"
        " ed.find('danger').focus(); ed.find('danger').click(); const clicked = look();"
        " await tick(); await tick(); await tick();"
        " return { clicked, back: look(), toast: $('#toast').textContent, said: said() };"
    )
    assert got["clicked"][2] == ["Cancelling…", "true", False, True, "job-j99-stage"]
    badge, line, button = got["back"]
    assert (badge, button) == ("running", ["Cancel job", None, False, True, None])
    assert STOPPING not in line
    assert got["toast"] == why
    assert got["said"] == [f"Cancel job j99: {why}"]
