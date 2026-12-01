#!/bin/bash
set -euo pipefail

COMPONENT=${1:-}
CANDIDATE=${2:-}

case "$COMPONENT" in
  api)
    TARGET=/etc/tracer/api.env
    VERIFY_ROLE=api
    ;;
  worker)
    TARGET=/etc/tracer/edge-worker.env
    VERIFY_ROLE=worker
    ;;
  health|transform-owner)
    echo "$COMPONENT cutover is intentionally not supported by this helper." >&2
    echo "Use the coordinated procedures in deploy/capsrv3/elasticsearch-roles/README.md." >&2
    exit 2
    ;;
  *)
    echo "usage: $0 {api|worker} /path/to/candidate.env" >&2
    exit 2
    ;;
esac

if [[ -z "$CANDIDATE" || ! -f "$CANDIDATE" ]]; then
  echo "candidate env file not found: $CANDIDATE" >&2
  exit 2
fi

if [[ ${EUID} -ne 0 ]]; then
  echo "run as root" >&2
  exit 2
fi

REPO=/opt/tracer/TRACe-ExploRer-TRACER
VERIFY="$REPO/deploy/capsrv3/bin/verify-es-identity.sh"

if [[ ! -x "$VERIFY" && ! -f "$VERIFY" ]]; then
  echo "verification helper not found: $VERIFY" >&2
  exit 2
fi

backup="${TARGET}.pre-${COMPONENT}-least-privilege-$(date -u +%Y%m%dT%H%M%SZ)"
timer_was_active=0
worker_started=0
swapped=0

restore_env() {
  if [[ $swapped -eq 1 && -f "$backup" ]]; then
    echo "==> Restoring previous $COMPONENT environment"
    install -o root -g root -m 0600 "$backup" "$TARGET"
  fi
}

restore_worker_timer() {
  if [[ "$COMPONENT" == "worker" && $timer_was_active -eq 1 ]]; then
    systemctl start tracer-edge-worker.timer
  fi
}

rollback() {
  local rc=$?
  set +e
  echo "==> Cutover failed; rolling back" >&2
  restore_env
  if [[ "$COMPONENT" == "api" ]]; then
    systemctl restart tracer-api.service
  elif [[ "$COMPONENT" == "worker" ]]; then
    restore_worker_timer
  fi
  echo "==> Rollback complete; backup retained at $backup" >&2
  exit "$rc"
}
trap rollback ERR INT TERM

echo "==> Verifying candidate Elasticsearch identity for $VERIFY_ROLE"
(
  set -a
  # shellcheck disable=SC1090
  source "$CANDIDATE"
  set +a
  bash "$VERIFY" "$VERIFY_ROLE"
)

if [[ "$COMPONENT" == "worker" ]]; then
  if systemctl is-active --quiet tracer-edge-worker.timer; then
    timer_was_active=1
    echo "==> Stopping worker timer for controlled credential cutover"
    systemctl stop tracer-edge-worker.timer
  fi

  echo "==> Waiting for any active worker invocation to finish"
  for _ in $(seq 1 180); do
    if ! systemctl is-active --quiet tracer-edge-worker.service; then
      break
    fi
    sleep 1
  done
  if systemctl is-active --quiet tracer-edge-worker.service; then
    echo "worker service did not become inactive within 180 seconds" >&2
    false
  fi

  state=/var/lib/tracer/tracer-edge-worker.json
  if [[ -f "$state" ]]; then
    python3 - "$state" <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    state = json.load(handle)

if state.get("in_progress") is not None:
    raise SystemExit("worker state has an in_progress interval; refusing credential cutover")
print("worker state is idle; watermark:", state.get("watermark"))
PY
  fi
fi

echo "==> Backing up current environment to $backup"
cp -a "$TARGET" "$backup"

echo "==> Installing candidate environment"
install -o root -g root -m 0600 "$CANDIDATE" "$TARGET"
swapped=1

if [[ "$COMPONENT" == "api" ]]; then
  echo "==> Restarting API with candidate identity"
  systemctl restart tracer-api.service

  echo "==> Waiting for API readiness"
  ready=0
  for _ in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8000/api/v2/status >/tmp/tracer-api-status.json; then
      ready=1
      break
    fi
    sleep 1
  done
  if [[ $ready -ne 1 ]]; then
    echo "API did not become ready" >&2
    false
  fi

  echo "==> Validating read-only API paths"
  curl -fsS http://127.0.0.1:8000/api/v2/status | python3 -m json.tool
  curl -fsS 'http://127.0.0.1:8000/api/v2/topology?start=now-1h&end=now&coverage=90' >/tmp/tracer-api-topology.json
  curl -fsS 'http://127.0.0.1:8000/api/v2/topology/asn?start=now-1h&end=now&coverage=90' >/tmp/tracer-api-asn.json
  python3 - <<'PY'
import json

for path in ("/tmp/tracer-api-topology.json", "/tmp/tracer-api-asn.json"):
    with open(path) as handle:
        payload = json.load(handle)
    summary = payload.get("summary") or {}
    print(path, {
        "returned_edges": summary.get("returned_edges"),
        "returned_nodes": summary.get("returned_nodes"),
        "resolution": payload.get("resolution"),
    })
PY
else
  echo "==> Running one controlled worker invocation with candidate identity"
  systemctl start tracer-edge-worker.service
  worker_started=1

  result=$(systemctl show tracer-edge-worker.service -p Result --value)
  if [[ "$result" != "success" ]]; then
    echo "worker one-shot result: $result" >&2
    journalctl -u tracer-edge-worker.service -n 100 --no-pager >&2
    false
  fi

  python3 - /var/lib/tracer/tracer-edge-worker.json <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    state = json.load(handle)

if state.get("in_progress") is not None:
    raise SystemExit("worker left an in_progress interval after credential cutover")
if not state.get("watermark"):
    raise SystemExit("worker state has no watermark after credential cutover")
print("worker credential validation succeeded; watermark:", state["watermark"])
PY

  restore_worker_timer
fi

trap - ERR INT TERM

echo "==> $COMPONENT least-privilege credential cutover succeeded"
echo "backup: $backup"
echo "new env: $TARGET"
