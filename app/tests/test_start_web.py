"""Start offers local uploads and only shows demos when the server has usable FCS files."""

import json
import shutil
import subprocess

import pytest

from test_datasets_page_web import NODE, PRELUDE, WEB

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
DEMOS = json.loads((WEB / "fixtures" / "GET__demos.json").read_text(encoding="utf-8"))["demos"]


@pytest.fixture
def start(tmp_path):
    shutil.copytree(WEB / "shared", tmp_path / "shared")
    shutil.copytree(WEB / "features" / "start", tmp_path / "features" / "start")
    shutil.copyfile(WEB / "fixtures" / "POST__demos__pbmc__load.json", tmp_path / "loaded.json")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")

    # demos is the list GET /demos returns, or a JS function to use as api.demos.
    def run(demos, action=""):
        if not isinstance(demos, str):
            demos = f"async () => ({{ demos: {json.dumps(demos)} }})"
        script = tmp_path / "run.js"
        script.write_text(
            PRELUDE.split("const booted =", 1)[0]
            + f"api.demos = {demos};\n"
            + """
const loaded = [], opened = [];
let picked = 0;
const response = JSON.parse(await readFile(new URL('./loaded.json', import.meta.url), 'utf8'));
api.loadDemo = async id => { loaded.push(id); return response; };
subscribe(EV.filesPick, () => picked++);
subscribe(EV.openTab, e => opened.push(e.key));
const { mount } = await import('./features/start/index.js');
const { viewFor } = await import('./shared/views.js');
mount();
viewFor('start').render(body);
await new Promise(setImmediate);
body.find('dropzone').click();
const before = loaded.length;
"""
            + action
            + """
await new Promise(setImmediate);
process.stdout.write(JSON.stringify({
  text: body.textContent, cards: body.findAll('demo').length,
  lists: body.findAll('demo-list').length, picked, before, loaded, opened,
  uploads: S.ws.uploads.map(u => u.name), activity: S.activity.map(a => a.msg),
}));
""",
            encoding="utf-8",
        )
        done = subprocess.run(
            [NODE, str(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@pytest.mark.parametrize("demos", [[], [{**d, "available": False} for d in DEMOS]])
def test_no_available_demos_keeps_start_empty_and_upload_usable(start, demos):
    got = start(demos)
    assert "Demo data" not in got["text"]
    assert got["cards"] == got["lists"] == 0
    assert got["picked"] == 1
    assert got["loaded"] == got["uploads"] == []


def test_a_failed_demo_list_shows_nothing_on_start(start):
    """Demos are optional and the image has none, so a failed GET /demos goes to the activity
    log and Start shows no error about a feature it never offered."""
    got = start("async () => { throw new Error('Failed to fetch'); }")
    assert "Demo data" not in got["text"]
    assert "Failed to fetch" not in got["text"]
    assert got["cards"] == got["lists"] == 0
    assert got["picked"] == 1
    assert "Demo data: Failed to fetch" in got["activity"]


def test_available_demo_loads_only_when_chosen(start):
    got = start(DEMOS, "body.find('demo').find('btn').click();")
    assert "Demo data" in got["text"]
    assert got["cards"] == got["lists"] == 1
    assert got["before"] == 0
    assert got["loaded"] == ["pbmc"]
    assert got["opened"] == ["upload:u3"]
    assert got["uploads"] == [f["name"] for f in DEMOS[0]["files"]]
