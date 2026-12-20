"""The list of the query parameters ``next`` keeps is written twice, in ``openartifact/security.py`` and in ``static/js/http.js``: a
test compares the two lists, and what each side makes of the same addresses, so they cannot drift (ADR-194)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from openartifact.security import NEXT_QUERY, next_target

JS = Path(__file__).resolve().parent.parent / "openartifact" / "static" / "js" / "http.js"
FILE = "0c1f8a52-6a3b-4f0e-9d2a-3b4c5d6e7f80"
ADDRESSES = [
    "/",
    "/?q=secret+text",
    "/?artifact=12",
    "/?artifact=12&tab=history",
    f"/?workbench={FILE}&tab=history&artifact=12&q=x",
    "/?artifact=12%26next%3Dhttps://evil.example",
    "/?artifact=<script>",
    "/?artifact=12&artifact=13",
    "/?artifact=a&artifact=13",
    "/?tab=History&artifact=1234567890",
    "/?artifact=12%23x&tab=a%3Fb",
    "/?artifact=&tab=",
    "/pipelines?artifact=7&x=1",
]

SCRIPT = """
const { NEXT_QUERY, signInTarget } = await import(process.argv[1]);
const out = { list: NEXT_QUERY, targets: JSON.parse(process.argv[2]).map((a) => {
  const [path, query = ""] = a.split("?");
  return signInTarget(path, query ? `?${query}` : "");
}) };
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_server_and_the_browser_keep_the_same_parameters_of_a_link() -> None:
    done = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, JS.as_uri(), json.dumps(ADDRESSES)],
        capture_output=True,
        text=True,
        check=True,
    )
    browser = json.loads(done.stdout)
    assert browser["list"] == NEXT_QUERY
    server = []
    for address in ADDRESSES:
        parts = urlsplit(address)
        server.append(next_target(parts.path, parts.query))
    assert browser["targets"] == server
