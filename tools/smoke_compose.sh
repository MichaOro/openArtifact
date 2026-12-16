#!/usr/bin/env bash
# Smoke test of deploy/docker-compose.yml as shipped (ADR-113): the application and the runner service, with the image given,
# a throw-away token and key, Execute Command on. A job is run through the API and must report the boundaries of the sandbox.
# Used by .github/workflows/ci.yml after the images are built:  tools/smoke_compose.sh openartifact:test openartifact-agent:test
# The second argument is the agent image of external coding agents (ADR-116); with it the compose file's agent-image service, the tools
# volume and the agents network are brought up with names of this run, and "openartifact external status" is run in the application
# container (the runner's socket, the agent image and the tools volume, no download). Without it only the application and the runner run.
# Needs Docker with compose and the development dependencies (httpx). Uses a project name, a scope and a random port of its own,
# and removes everything it made (containers, volumes, the temporary deploy/.env); it refuses to run when deploy/.env exists.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${1:?usage: smoke_compose.sh IMAGE [AGENT_IMAGE]}"
AGENT_IMAGE="${2:-}"
PREFIX="${OA_SMOKE_PREFIX:-oa-smoke}"  # the start of the name of every Docker object of this run
PROJECT="$PREFIX-$$"
TAG="$PREFIX-$$"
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
# names of this run only: the compose file's fixed names (the tools volume, the relay volume, the agents network) must not meet those of a real deployment
compose() {
  OPENARTIFACT_TAG="$TAG" OPENARTIFACT_PUBLISHED_PORT="$FREE_PORT" OPENARTIFACT_RUNNER_SCOPE="$PROJECT" \
    OPENARTIFACT_AGENT_IMAGE="${AGENT_IMAGE:-$PROJECT-no-agent-image}" OPENARTIFACT_AGENT_TOOLS_VOLUME="$PROJECT-tools" \
    OPENARTIFACT_AGENT_NETWORK="$PROJECT-agents" OPENARTIFACT_RELAY_VOLUME="$PROJECT-relay" \
    docker compose -p "$PROJECT" -f deploy/docker-compose.yml "$@"
}
cleanup() {
  compose logs --no-color --tail 40 >&2 || true
  compose down -v --remove-orphans > /dev/null 2>&1 || true
  docker rmi "ghcr.io/michaoro/openartifact:$TAG" > /dev/null 2>&1 || true
  rm -f "$ENV_FILE"
}
trap cleanup EXIT

if [ -n "$AGENT_IMAGE" ]; then
  compose up -d --no-build --pull never
else
  compose up -d --no-build --pull never openartifact runner
fi
BASE="http://127.0.0.1:${FREE_PORT}"
for i in $(seq 1 90); do
  if curl -sf "$BASE/health" > /dev/null; then break; fi
  [ "$i" -eq 90 ] && { echo "FAIL: no healthy application within 45 seconds" >&2; exit 1; }
  sleep 0.5
done
echo "application healthy on $BASE"
OA_SMOKE_BASE="$BASE" OA_SMOKE_TOKEN="$TOKEN" uv run --no-sync python tools/smoke_compose_job.py
if [ -n "$AGENT_IMAGE" ]; then
  # the one-shot service ended with 0 (an exited container is not a failure), the network has the option, the volume the mode of /tools
  [ "$(docker inspect -f '{{.State.ExitCode}}' "$PROJECT-agent-image-1")" = "0" ] || { echo "FAIL: agent-image did not end with 0" >&2; exit 1; }
  [ "$(docker network inspect -f '{{index .Options "com.docker.network.bridge.enable_icc"}}' "$PROJECT-agents")" = "false" ] \
    || { echo "FAIL: the agents network has no enable_icc false" >&2; exit 1; }
  echo "--- openartifact external status (in the application container)"
  STATUS="$(compose exec -T openartifact openartifact external status)" || { echo "$STATUS" >&2; echo "FAIL: external status" >&2; exit 1; }
  echo "$STATUS"
  echo "$STATUS" | grep -q "runner: reachable" && echo "$STATUS" | grep -q "agent image: present" && echo "$STATUS" | grep -q "tools volume: mounted" \
    || { echo "FAIL: external status does not report a working setup" >&2; exit 1; }
  # the key of a ping is read from the stored credentials by name (SMOKE_SECRET was stored by the job above); the operator's network switch for
  # agents is off here, so the ping must stop at the policy and say which setting - after it found the credential, before any job started
  if PING="$(compose exec -T openartifact openartifact external ping claude-code --secret SMOKE_SECRET 2>&1)"; then
    echo "$PING" >&2; echo "FAIL: the ping ran although the agents' network is not allowed" >&2; exit 1
  fi
  echo "$PING" | grep -q "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" \
    || { echo "$PING" >&2; echo "FAIL: the ping did not stop at the network switch" >&2; exit 1; }
fi
echo "compose smoke test passed"
