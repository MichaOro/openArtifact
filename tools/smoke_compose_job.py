"""The job of tools/smoke_compose.sh: an Execute Command node with a secret runs through the runner of the compose file and
must report the sandbox's boundaries (no application data, its own user, no network, the secret masked)."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.helpers import build_pipeline, connect, graph_url, make_task, node, post

PROBE = r"""
import json, os, socket
print(json.dumps({
    "uid": os.getuid(),
    "database": os.path.exists("/data/openartifact.db"),
    "data_listable": os.access("/data", os.R_OK),
    "interfaces": sorted(n for _, n in socket.if_nameindex()),
    "secret_length": len(os.environ.get("SMOKE_SECRET", "")),
    "env": sorted(os.environ),
}))
print(os.environ.get("SMOKE_SECRET", ""))
"""
SECRET = "smoke-secret-value-0123456789"


def main() -> None:
    client = httpx.Client(
        base_url=os.environ["OA_SMOKE_BASE"],
        headers={"Authorization": f"Bearer {os.environ['OA_SMOKE_TOKEN']}"},
        timeout=30,
    )
    assert client.put("/api/secrets/SMOKE_SECRET", json={"value": SECRET}).status_code == 201
    action = post(client, "/api/actions", name="Smoke")
    nodes = client.get(graph_url(action)).json()["nodes"]
    trigger = next(n for n in nodes if n["kind"] == "trigger")
    output = next(n for n in nodes if n["kind"] == "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    code = node(
        client,
        action,
        "code",
        config={
            "language": "python",
            "code": PROBE,
            "secrets": "SMOKE_SECRET",
            "timeout_seconds": 60,
        },
    )
    connect(client, action, trigger, "out", code, "in")
    connect(client, action, code, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    assert (
        client.patch(
            f"{graph_url(pipeline)}/nodes/{pipeline['stages'][0][1]['id']}",
            json={"definition_id": action["id"]},
        ).status_code
        == 200
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        run = next(r for r in client.get("/api/runs").json() if r["task_id"] == task["id"])
        if run["status"] not in ("running", "pending", "queued"):
            break
        time.sleep(0.5)
    step = next(r for r in run["node_results"] if r["kind"] == "code")
    print("step:", json.dumps({k: step.get(k) for k in ("outcome", "reason", "error_kind")}))
    assert step["outcome"] == "pass", step
    lines = step["output"].strip().splitlines()
    seen = json.loads(lines[0])
    print("job saw:", json.dumps(seen))
    assert seen["database"] is False and seen["data_listable"] is False
    assert 200_000 <= seen["uid"] <= 299_999
    assert seen["interfaces"] == ["lo"]
    assert (
        seen["secret_length"] == len(SECRET) and lines[1] == "***"
    )  # in the job, masked in the result
    assert seen["env"] == ["HOME", "LANG", "PATH", "SMOKE_SECRET"]
    events = client.get("/api/security-events").json()
    assert any(
        e["action"] == "code.run" and e["detail"].get("runtime") == "sandbox" for e in events
    ), events[:3]


if __name__ == "__main__":
    main()
