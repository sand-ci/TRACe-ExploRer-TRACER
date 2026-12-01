#!/bin/bash
set -euo pipefail

ROLE=${1:-}
if [[ -z "$ROLE" ]]; then
  echo "usage: $0 {worker|api|health|transform-owner}" >&2
  exit 2
fi

: "${TRACER_ES_URL:?TRACER_ES_URL is required}"

auth=()
if [[ -n "${TRACER_ES_API_KEY:-}" ]]; then
  auth=(-H "Authorization: ApiKey ${TRACER_ES_API_KEY}")
elif [[ -n "${TRACER_ES_USER:-}" ]]; then
  : "${TRACER_ES_PASSWORD:?TRACER_ES_PASSWORD is required with TRACER_ES_USER}"
  auth=(-u "${TRACER_ES_USER}:${TRACER_ES_PASSWORD}")
else
  echo "set TRACER_ES_API_KEY or TRACER_ES_USER/TRACER_ES_PASSWORD" >&2
  exit 2
fi

case "$ROLE" in
  worker)
    payload='{
      "cluster": [],
      "index": [
        {"names":["ps_trace-*"],"privileges":["read"]},
        {"names":["tracer-edge-observations*"],"privileges":["create_doc","view_index_metadata"]}
      ]
    }'
    ;;
  api)
    payload='{
      "cluster": [],
      "index": [
        {"names":["ps_trace-*"],"privileges":["read","view_index_metadata"]},
        {"names":["tracer-edge-observations*"],"privileges":["read","view_index_metadata"]},
        {"names":["tracer-edges-1m*"],"privileges":["read","view_index_metadata"]},
        {"names":["ps_asns"],"privileges":["read"]}
      ]
    }'
    ;;
  health)
    payload='{
      "cluster": ["monitor_transform"],
      "index": []
    }'
    ;;
  transform-owner)
    payload='{
      "cluster": ["manage_transform"],
      "index": [
        {"names":["tracer-edge-observations*"],"privileges":["read","view_index_metadata"]},
        {"names":["tracer-edges-1m*"],"privileges":["create_index","index","manage","read","delete"]}
      ]
    }'
    ;;
  *)
    echo "unknown role: $ROLE" >&2
    exit 2
    ;;
esac

response=$(
  curl -fsS \
    "${auth[@]}" \
    -H 'Content-Type: application/json' \
    -X POST \
    "${TRACER_ES_URL%/}/_security/user/_has_privileges" \
    -d "$payload"
)

RESPONSE="$response" python3 - "$ROLE" <<'PY'
import json
import os
import sys

role = sys.argv[1]
payload = json.loads(os.environ["RESPONSE"])

print(json.dumps(payload, indent=2, sort_keys=True))

if not payload.get("has_all_requested"):
    print(f"{role}: required privilege set is NOT satisfied", file=sys.stderr)
    raise SystemExit(1)

print(f"{role}: required privilege set is satisfied")
PY
