"""Call main's frontend parsers from pytest (needs Node 22+, no npm packages)."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("parse.mjs")
FRONTEND_API = Path(__file__).resolve().parents[3] / "frontend" / "src" / "api"
NODE = shutil.which("node")
requires_node = pytest.mark.skipif(NODE is None or not FRONTEND_API.is_dir(), reason="needs node and frontend/src/api")


def parse(module: str, fn: str, *args):
    """Run frontend/src/api/<module>.ts:<fn>(*args); return its result or fail with its error."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump([{"module": module, "fn": fn, "args": list(args)}], f)
    run = subprocess.run([NODE, "--experimental-strip-types", "--no-warnings", str(SCRIPT), f.name],
                         capture_output=True, text=True, timeout=60)
    Path(f.name).unlink(missing_ok=True)
    assert run.returncode == 0, run.stderr
    (result,) = json.loads(run.stdout)
    assert result["ok"], f"main's frontend rejected the response: {result['error']}"
    return result["value"]
