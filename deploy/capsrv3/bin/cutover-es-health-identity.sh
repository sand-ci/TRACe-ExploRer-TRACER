#!/bin/bash
set -euo pipefail

CANDIDATE=${1:-}
REPO=/opt/tracer/TRACe-ExploRer-TRACER
VERIFY="$REPO/deploy/capsrv3/bin/verify-es-identity.sh"
STAGED_UNIT="$REPO/deploy/capsrv3/systemd/tracer-health-check.health-env.service"
LIVE_UNIT=/etc/systemd/system/tracer-health-check.service
TARGET_ENV=/etc/tracer/health.env
CUTOVER_MARKER=/etc/tracer/health-env-cutover.enabled
CHECKMK_WRAPPER=/usr/lib/check_mk_agent/local/check_tracer

if [[ ${EUID} -ne 0 ]]; then
  echo "run as root" >&2
  exit 2
fi

if [[ -z "$CANDIDATE" || ! -f "$CANDIDATE" ]]; then
  echo "usage: $0 /path/to/health.env.candidate" >&2
  exit 2
fi

if [[ ! -f "$VERIFY" || ! -f "$STAGED_UNIT" ]]; then
  echo "required repository cutover files are missing" >&2
  exit 2
fi

if [[ ! -f "$CHECKMK_WRAPPER" ]]; then
  echo "CheckMK wrapper not found: $CHECKMK_WRAPPER" >&2
  exit 1
fi

if ! grep -Fq '/etc/tracer/health.env' "$CHECKMK_WRAPPER"; then
  echo "CheckMK wrapper is not yet configured for /etc/tracer/health.env" >&2
  echo "Update the AGLT2 Ansible-managed wrapper first; refusing split credential sources." >&2
  exit 1
fi

backup_unit="${LIVE_UNIT}.pre-health-identity-$(date -u +%Y%m%dT%H%M%SZ)"
backup_env=""
swapped_unit=0
swapped_env=0

rollback() {
  local rc=$?
  set +e
  echo "==> Health credential cutover failed; rolling back" >&2
  rm -f "$CUTOVER_MARKER"
  if [[ $swapped_unit -eq 1 && -f "$backup_unit" ]]; then
    install -o root -g root -m 0644 "$backup_unit" "$LIVE_UNIT"
  fi
  if [[ $swapped_env -eq 1 ]]; then
    if [[ -n "$backup_env" && -f "$backup_env" ]]; then
      install -o root -g root -m 0600 "$backup_env" "$TARGET_ENV"
    else
      rm -f "$TARGET_ENV"
    fi
  fi
  systemctl daemon-reload
  systemctl start tracer-health-check.service >/dev/null 2>&1 || true
  echo "==> Rollback complete" >&2
  exit "$rc"
}
trap rollback ERR INT TERM

echo "==> Verifying candidate tracer-health identity"
(
  set -a
  # shellcheck disable=SC1090
  source "$CANDIDATE"
  set +a
  bash "$VERIFY" health
)

echo "==> Backing up installed health unit"
cp -a "$LIVE_UNIT" "$backup_unit"

if [[ -f "$TARGET_ENV" ]]; then
  backup_env="${TARGET_ENV}.pre-health-identity-$(date -u +%Y%m%dT%H%M%SZ)"
  echo "==> Backing up existing health env to $backup_env"
  cp -a "$TARGET_ENV" "$backup_env"
fi

echo "==> Installing dedicated health environment"
install -o root -g root -m 0600 "$CANDIDATE" "$TARGET_ENV"
swapped_env=1

echo "==> Installing dedicated health-env systemd unit"
install -o root -g root -m 0644 "$STAGED_UNIT" "$LIVE_UNIT"
swapped_unit=1
systemctl daemon-reload
systemd-analyze verify "$LIVE_UNIT"

echo "==> Running health service with dedicated credential"
systemctl start tracer-health-check.service || true

if [[ ! -f /var/lib/tracer/tracer-health.json ]]; then
  echo "health snapshot was not written" >&2
  false
fi

echo "==> Validating credential-sensitive health checks"
python3 - /var/lib/tracer/tracer-health.json <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    payload = json.load(handle)

checks = {item.get("name"): item for item in payload.get("checks") or []}

for name in ("transform", "api_status"):
    check = checks.get(name)
    if not check:
        raise SystemExit(f"missing required health check: {name}")
    if check.get("status") == "critical":
        raise SystemExit(
            f"{name} is critical after health credential cutover: {check.get('message')}"
        )

transform = checks["transform"]
if "unable to read transform health" in str(transform.get("message", "")).lower():
    raise SystemExit("transform health query failed with dedicated credential")

print("effective health status:", payload.get("status"))
print("transform:", transform.get("status"), transform.get("message"))
print("api_status:", checks["api_status"].get("status"), checks["api_status"].get("message"))
PY

echo "==> Validating CheckMK wrapper executes with the coordinated env"
checkmk_output=$("$CHECKMK_WRAPPER" || true)
printf '%s
' "$checkmk_output"

if printf '%s
' "$checkmk_output" | grep -Eiq 'unable to read transform health|authentication|security_exception|unauthorized'; then
  echo "CheckMK wrapper reports an Elasticsearch credential failure" >&2
  false
fi

echo "==> Marking coordinated health-env cutover active"
install -o root -g root -m 0644 /dev/null "$CUTOVER_MARKER"

trap - ERR INT TERM

echo "==> Dedicated tracer-health credential cutover succeeded"
echo "unit backup: $backup_unit"
if [[ -n "$backup_env" ]]; then
  echo "env backup: $backup_env"
fi
echo "marker: $CUTOVER_MARKER"
echo "Future deploys will preserve the health-env systemd unit while this marker exists."
