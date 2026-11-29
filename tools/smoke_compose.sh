#!/usr/bin/env bash
# Smoke test of deploy/docker-compose.yml as shipped (ADR-113): the application and the runner service, with the image given,
# a throw-away token and key, Execute Command on. A job is run through the API and must report the boundaries of the sandbox.
# Used by .github/workflows/ci.yml after the image is built:  tools/smoke_compose.sh openartifact:test
# Needs Docker with compose and the development dependencies (httpx). Uses a project name, a scope and a random port of its own,
# and removes everything it made (containers, volumes, the temporary deploy/.env); it refuses to run when deploy/.env exists.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${1:?usage: smoke_compose.sh IMAGE}"
PROJECT="oa-smoke-$$"
TAG="smoke-$$"
ENV_FILE="deploy/.env"
[ -e "$ENV_FILE" ] && { echo "deploy/.env exists: not touching it" >&2; exit 2; }

TOKEN="$(head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n' | head -c 64)"
KEY="$(head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n' | head -c 64)"
umask 077
cat > "$ENV_FILE" <<ENV
OPENARTIFACT_API_TOKEN=$TOKEN
OPENARTIFACT_SECRET_KEY=$KEY
OPENARTIFACT_CODE_NODES_ENABLED=true
OPENARTIFACT_ALLOWED_HOSTS=127.0.0.1,localhost
ENV
docker tag "$IMAGE" "ghcr.io/michaoro/openartifact:$TAG"
FREE_PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
compose() {
  OPENARTIFACT_TAG="$TAG" OPENARTIFACT_PUBLISHED_PORT="$FREE_PORT" OPENARTIFACT_RUNNER_SCOPE="$PROJECT" \
    docker compose -p "$PROJECT" -f deploy/docker-compose.yml "$@"
}
cleanup() {
  compose logs --no-color --tail 40 >&2 || true
  compose down -v --remove-orphans > /dev/null 2>&1 || true
  docker rmi "ghcr.io/michaoro/openartifact:$TAG" > /dev/null 2>&1 || true
  rm -f "$ENV_FILE"
}
trap cleanup EXIT

compose up -d --no-build --pull never
BASE="http://127.0.0.1:${FREE_PORT}"
for i in $(seq 1 90); do
  if curl -sf "$BASE/health" > /dev/null; then break; fi
  [ "$i" -eq 90 ] && { echo "FAIL: no healthy application within 45 seconds" >&2; exit 1; }
  sleep 0.5
done
echo "application healthy on $BASE"
OA_SMOKE_BASE="$BASE" OA_SMOKE_TOKEN="$TOKEN" uv run --no-sync python tools/smoke_compose_job.py
echo "compose smoke test passed"
