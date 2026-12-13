"""Helpers of the tests of external agents (ADR-116): a git server over HTTP with a token, and a stand-in for the CLI."""

from __future__ import annotations

import base64
import os
import subprocess
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

TRANSCRIPT = Path(__file__).parent / "fixtures" / "claude_code_stream_json_s0.jsonl"


@dataclass
class GitServer:
    """A bare repository served over HTTP; it asks for HTTP Basic with ``x-access-token`` and the token, like GitHub."""

    root: Path
    token: str
    port: int = 0
    requests: list[tuple[str, str, bool]] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/repo.git"

    @property
    def repository(self) -> Path:
        return self.root / "repo.git"

    def git(self, *arguments: str, cwd: Path | None = None) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *arguments],
            cwd=cwd or self.repository, check=True, capture_output=True, text=True,
        )  # fmt: skip
        return done.stdout

    def start(self) -> None:
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(self.repository)], check=True
        )
        self.git("config", "http.receivepack", "true")
        work = self.root / "seed"
        subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
        (work / "README").write_text("hello\n")
        self.git("add", ".", cwd=work)
        self.git("commit", "-qm", "init", cwd=work)
        self.git("push", "-q", str(self.repository), "main", cwd=work)
        expected = "Basic " + base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        server_ref = self
        backend = (
            subprocess.run(
                ["git", "--exec-path"], check=True, capture_output=True, text=True
            ).stdout.strip()
            + "/git-http-backend"
        )

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args: Any) -> None:
                pass

            def handle_any(self) -> None:
                path, _, query = self.path.partition("?")
                allowed = self.headers.get("Authorization") == expected
                server_ref.requests.append((self.command, path, allowed))
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                if not allowed:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                env = {
                    **os.environ,
                    "GIT_PROJECT_ROOT": str(server_ref.root),
                    "GIT_HTTP_EXPORT_ALL": "1",
                    "PATH_INFO": path,
                    "QUERY_STRING": query,
                    "REQUEST_METHOD": self.command,
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    "CONTENT_LENGTH": str(length),
                    "REMOTE_USER": "x",
                    "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                    "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
                }
                out = subprocess.run(
                    [backend], input=body, env=env, capture_output=True, check=False
                ).stdout
                head, _, rest = out.partition(b"\r\n\r\n")
                status = 200
                headers: list[tuple[str, str]] = []
                for line in head.split(b"\r\n"):
                    key, _, value = line.partition(b": ")
                    if key.lower() == b"status":
                        status = int(value.split()[0])
                    elif key:
                        headers.append((key.decode(), value.decode()))
                self.send_response(status)
                for name, text in headers:
                    self.send_header(name, text)
                self.send_header("Content-Length", str(len(rest)))
                self.end_headers()
                self.wfile.write(rest)

            do_GET = do_POST = handle_any  # noqa: N815

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


FAKE_CLAUDE = """#!/bin/sh
# a stand-in for the CLI: records what it was given, changes a file, prints a transcript
printf '%s\\n' "$*" > "$FAKE_LOG.argv"
env > "$FAKE_LOG.env"
cat > "$FAKE_LOG.stdin"
ls -A > "$FAKE_LOG.ls"
if [ -n "$FAKE_MERGE" ]; then
  # what the job left for a CLI that is asked to resolve a merge (ADR-183): is a merge in progress, which files are in conflict, and what is in them
  if [ -f .git/MERGE_HEAD ]; then echo yes > "$FAKE_LOG.merging"; else echo no > "$FAKE_LOG.merging"; fi
  git diff --name-only --diff-filter=U > "$FAKE_LOG.unmerged"
  for f in $(cat "$FAKE_LOG.unmerged"); do cat "$f" > "$FAKE_LOG.conflicted"; done
  git log --format=%H -n 1 > "$FAKE_LOG.head_at_start"
  case "$FAKE_MERGE" in
    resolve|resolve-commit)
      # resolves every conflict the way a prompt would say, stages the file; the second also commits the merge itself
      for f in $(cat "$FAKE_LOG.unmerged"); do printf 'resolved by the cli\\n' > "$f"; git add "$f"; done
      if [ "$FAKE_MERGE" = resolve-commit ]; then git -c user.name=cli -c user.email=cli@example.org commit -q --no-edit; fi ;;
    ours)
      for f in $(cat "$FAKE_LOG.unmerged"); do git checkout -q --ours -- "$f"; git add "$f"; done ;;
    add)
      # stages the files with the markers still in them: nothing is unmerged any more, and nothing is resolved
      for f in $(cat "$FAKE_LOG.unmerged"); do git add "$f"; done ;;
    abort) git merge --abort ;;
    rewind) git reset -q --hard HEAD^; git reset -q --hard HEAD^ ;;
  esac
fi
echo "hello from the agent" > "${FAKE_FILE:-hello.txt}"
if [ -n "$FAKE_PROBE" ]; then
  # can a child of the job script read the job script's environment?
  if cat "/proc/$PPID/environ" > "$FAKE_LOG.parent_environ" 2>/dev/null; then echo readable > "$FAKE_LOG.probe"; else echo denied > "$FAKE_LOG.probe"; fi
fi
if [ -n "$FAKE_DIFF" ]; then
  # a review: the difference of the working branch to the target as the job fetched it (ADR-183), and what kind of clone it is
  git diff "origin/$FAKE_DIFF...HEAD" > "$FAKE_LOG.diff" 2>&1
  git rev-parse --is-shallow-repository > "$FAKE_LOG.shallow" 2>&1
  git log --format=%H "origin/$FAKE_DIFF" > "$FAKE_LOG.targetlog" 2>&1
fi
if [ -n "$FAKE_EVIL_CONFIG" ]; then git config --local url."http://127.0.0.1:9/".insteadOf "$FAKE_EVIL_CONFIG"; fi
if [ -n "$FAKE_EVIL_HOOK" ]; then
  mkdir -p .git/hooks
  printf '#!/bin/sh\\nenv > "$FAKE_LOG.hook_env"\\n' > .git/hooks/pre-commit
  cp .git/hooks/pre-commit .git/hooks/pre-push
  chmod +x .git/hooks/pre-commit .git/hooks/pre-push
fi
if [ -n "$FAKE_REWRITE" ]; then
  # a CLI that rewrites the history of the branch it was given: it amends the commit it started from
  echo rewritten >> README
  git -c user.name=cli -c user.email=cli@example.org commit -qa --amend -m rewritten
fi
if [ -n "$FAKE_COMMIT" ]; then
  # a CLI that commits its own work
  echo "by the cli" > by-cli.txt
  git add by-cli.txt
  git -c user.name=cli -c user.email=cli@example.org commit -qm "by the cli"
fi
if [ "$FAKE_NOCHANGE" = 1 ]; then rm -f "${FAKE_FILE:-hello.txt}"; fi
cat "$FAKE_TRANSCRIPT"
exit "${FAKE_EXIT:-0}"
"""


def fake_claude(directory: Path) -> Path:
    path = directory / "claude"
    path.write_text(FAKE_CLAUDE)
    path.chmod(0o755)
    return path
