"""Runs app/web modules in Node, for the tests that hold the web's numbers and words against the
server's: the modules are copied into a folder marked as ES modules, the inputs are written to a
JSON file the script reads as IN, and the script returns what its body returns, as JSON. Numbers
the JSON cannot carry (-0, NaN, infinities) go in as strings and come back through Number()."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
FIX = WEB / "fixtures"
NODE = shutil.which("node")
# the web folders the report's checks import: pure modules only, no DOM
FOLDERS = ("shared", "features/cluster-panel", "features/report")


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def node_runner(root: Path, imports: dict[str, str]):
    """run(body, inputs=None) -> the value body returns, with each of imports
    ({name: web-relative path}) imported as `name` and inputs readable as IN."""
    for rel in FOLDERS:
        shutil.copytree(WEB / rel, root / rel, dirs_exist_ok=True)
    (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    head = "import { readFileSync } from 'node:fs';\n" + "".join(
        f"import * as {name} from './{rel}';\n" for name, rel in imports.items()
    )
    script, data = root / "run.js", root / "in.json"

    def run(body: str, inputs=None):
        data.write_text(json.dumps(inputs), encoding="utf-8")
        script.write_text(
            head + f"const IN = JSON.parse(readFileSync({json.dumps(str(data))}, 'utf8'));\n"
            f"const out = (() => {{ {body} }})();\n"
            "process.stdout.write(JSON.stringify(out === undefined ? null : out));\n",
            encoding="utf-8",
        )
        done = subprocess.run(
            [NODE, str(script)], capture_output=True, text=True, timeout=300, check=False,
            encoding="utf-8",
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


def same(a, b, path="") -> None:
    """a equals b to the last bit of every float (JSON drops the sign of -0, so 0 == -0 here),
    with the first difference named by its path."""
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), (path, sorted(set(a) ^ set(b)))
        for k in a:
            same(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        assert len(a) == len(b), (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a == b, (path, a, b)
    else:
        assert a == b, (path, a, b)
