#!/bin/bash
set -euo pipefail

CANDIDATE=""
APPLY=0
TRANSFORM_ID="tracer-edges-1m"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --candidate)
      CANDIDATE=${2:-}
      shift 2
      ;;
    --transform-id)
      TRANSFORM_ID=${2:-}
      shift 2
      ;;
    --apply)
      APPLY=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
usage:
  handoff-es-transform-owner.sh --candidate /path/to/transform-owner.env [--transform-id ID] [--apply]

Without --apply the command verifies the candidate and prints the current
transform authorization/stats without changing the transform.

With --apply it performs a benign description update through Elasticsearch's
transform update API so the transform stores the candidate identity's
authorization for subsequent execution.
EOF
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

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
AUDIT_DIR=/var/lib/tracer
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
AUDIT_FILE="$AUDIT_DIR/transform-owner-handoff-$STAMP.json"

if [[ ! -f "$VERIFY" ]]; then
  echo "verification helper not found: $VERIFY" >&2
  exit 2
fi

set -a
# shellcheck disable=SC1090
source "$CANDIDATE"
set +a

: "${TRACER_ES_URL:?TRACER_ES_URL is required}"

auth=()
if [[ -n "${TRACER_ES_API_KEY:-}" ]]; then
  auth=(-H "Authorization: ApiKey ${TRACER_ES_API_KEY}")
elif [[ -n "${TRACER_ES_USER:-}" ]]; then
  : "${TRACER_ES_PASSWORD:?TRACER_ES_PASSWORD is required with TRACER_ES_USER}"
  auth=(-u "${TRACER_ES_USER}:${TRACER_ES_PASSWORD}")
else
  echo "candidate must define TRACER_ES_API_KEY or TRACER_ES_USER/TRACER_ES_PASSWORD" >&2
  exit 2
fi

es_curl() {
  curl -fsS     "${auth[@]}"     -H 'Content-Type: application/json'     "$@"
}

echo "==> Verifying transform-owner privilege contract"
bash "$VERIFY" transform-owner

echo "==> Reading current transform configuration and stats"
before_config=$(es_curl "${TRACER_ES_URL%/}/_transform/$TRANSFORM_ID")
before_stats=$(es_curl "${TRACER_ES_URL%/}/_transform/$TRANSFORM_ID/_stats")

read -r before_state before_health before_checkpoint before_index_failures before_search_failures <<EOF
$(BEFORE_STATS="$before_stats" python3 - <<'PY'
import json
import os

payload = json.loads(os.environ["BEFORE_STATS"])
items = payload.get("transforms") or []
if len(items) != 1:
    raise SystemExit(f"expected one transform, got {len(items)}")
item = items[0]
health = item.get("health") or {}
checkpointing = item.get("checkpointing") or {}
last = checkpointing.get("last") or {}
stats = item.get("stats") or {}
print(
    item.get("state") or "unknown",
    health.get("status") or "unknown",
    last.get("checkpoint") or 0,
    stats.get("index_failures") or 0,
    stats.get("search_failures") or 0,
)
PY
)
EOF

echo "current state=$before_state health=$before_health checkpoint=$before_checkpoint index_failures=$before_index_failures search_failures=$before_search_failures"

authorization_before=$(BEFORE_CONFIG="$before_config" python3 - <<'PY'
import json
import os

payload = json.loads(os.environ["BEFORE_CONFIG"])
items = payload.get("transforms") or []
if len(items) != 1:
    raise SystemExit(f"expected one transform, got {len(items)}")
print(json.dumps(items[0].get("authorization"), sort_keys=True))
PY
)
echo "current authorization=$authorization_before"

if [[ "$APPLY" -ne 1 ]]; then
  echo "==> Dry run only; no transform update performed"
  echo "Re-run with --apply after reviewing the candidate privilege result and current transform state."
  exit 0
fi

if [[ "$before_state" != "started" || "$before_health" != "green" ]]; then
  echo "transform must be started/green before authorization handoff" >&2
  exit 1
fi

install -d -o tracer -g tracer -m 0750 "$AUDIT_DIR"

description=$(BEFORE_CONFIG="$before_config" python3 - <<'PY'
import json
import os

payload = json.loads(os.environ["BEFORE_CONFIG"])
items = payload.get("transforms") or []
item = items[0]
description = item.get("description")
if not description:
    description = ((item.get("_meta") or {}).get("description")) or "TRACER 1-minute observed edge rollup"
print(description)
PY
)

update_payload=$(DESCRIPTION="$description" python3 - <<'PY'
import json
import os
print(json.dumps({"description": os.environ["DESCRIPTION"]}))
PY
)

echo "==> Applying benign transform update as candidate owner"
update_response=$(
  es_curl     -X POST     "${TRACER_ES_URL%/}/_transform/$TRANSFORM_ID/_update"     -d "$update_payload"
)

after_config=$(es_curl "${TRACER_ES_URL%/}/_transform/$TRANSFORM_ID")
after_stats=$(es_curl "${TRACER_ES_URL%/}/_transform/$TRANSFORM_ID/_stats")

AUDIT_FILE="$AUDIT_FILE" BEFORE_CONFIG="$before_config" BEFORE_STATS="$before_stats" UPDATE_RESPONSE="$update_response" AFTER_CONFIG="$after_config" AFTER_STATS="$after_stats" python3 - <<'PY'
import json
import os
from pathlib import Path

out = {
    "before_config": json.loads(os.environ["BEFORE_CONFIG"]),
    "before_stats": json.loads(os.environ["BEFORE_STATS"]),
    "update_response": json.loads(os.environ["UPDATE_RESPONSE"]),
    "after_config": json.loads(os.environ["AFTER_CONFIG"]),
    "after_stats": json.loads(os.environ["AFTER_STATS"]),
}
path = Path(os.environ["AUDIT_FILE"])
path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
path.chmod(0o640)
print(path)
PY

AFTER_CONFIG="$after_config" AFTER_STATS="$after_stats" python3 - <<'PY'
import json
import os

config = json.loads(os.environ["AFTER_CONFIG"])
stats_payload = json.loads(os.environ["AFTER_STATS"])

items = config.get("transforms") or []
if len(items) != 1:
    raise SystemExit(f"expected one transform config, got {len(items)}")
authorization = items[0].get("authorization")
if not authorization:
    raise SystemExit("updated transform has no stored authorization metadata")

stats_items = stats_payload.get("transforms") or []
if len(stats_items) != 1:
    raise SystemExit(f"expected one transform stats record, got {len(stats_items)}")
item = stats_items[0]
health = (item.get("health") or {}).get("status")
state = item.get("state")
stats = item.get("stats") or {}
checkpoint = ((item.get("checkpointing") or {}).get("last") or {}).get("checkpoint")

print("stored authorization:", json.dumps(authorization, sort_keys=True))
print("state:", state)
print("health:", health)
print("checkpoint:", checkpoint)
print("index_failures:", stats.get("index_failures", 0))
print("search_failures:", stats.get("search_failures", 0))

if state != "started":
    raise SystemExit(f"transform state after handoff is {state!r}, expected 'started'")
if health != "green":
    raise SystemExit(f"transform health after handoff is {health!r}, expected 'green'")
if (stats.get("index_failures") or 0) != 0:
    raise SystemExit("transform reports index failures after handoff")
if (stats.get("search_failures") or 0) != 0:
    raise SystemExit("transform reports search failures after handoff")
PY

echo "==> Transform-owner authorization handoff succeeded"
echo "audit snapshot: $AUDIT_FILE"
echo "Monitor the next checkpoint and production health before retiring the previous broad credential."
