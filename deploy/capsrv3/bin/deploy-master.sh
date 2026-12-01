#!/bin/bash
set -euo pipefail

REPO=/opt/tracer/TRACe-ExploRer-TRACER
BRANCH=${TRACER_DEPLOY_BRANCH:-master}
SERVICE_USER=tracer

if [[ ${EUID} -ne 0 ]]; then
  echo "deploy-master.sh must run as root; it drops privileges to $SERVICE_USER for repository work" >&2
  exit 2
fi

as_tracer() {
  sudo -u "$SERVICE_USER" -H -- "$@"
}

cd "$REPO"

echo "==> Fetching $BRANCH as $SERVICE_USER"
as_tracer git fetch origin
as_tracer git checkout "$BRANCH"
as_tracer git pull --ff-only origin "$BRANCH"

echo "==> Installing backend as $SERVICE_USER"
as_tracer backend-v2/.venv/bin/python -m pip install -e 'backend-v2[test]'

echo "==> Running backend unit tests as $SERVICE_USER"
as_tracer bash -c 'cd backend-v2 && .venv/bin/python -m unittest discover -s tests -v'

echo "==> Installing topology analyzer as $SERVICE_USER"
as_tracer topology-analyzer/.venv/bin/python -m pip install -e topology-analyzer

echo "==> Running topology-analyzer unit tests as $SERVICE_USER"
as_tracer bash -c 'cd topology-analyzer && .venv/bin/python -m unittest discover -s tests -v'

echo "==> Building frontend as $SERVICE_USER"
as_tracer bash -c 'cd frontend-v2 && npm install && npm run build'

echo "==> Installing managed health-check unit"
if [[ -f /etc/tracer/health-env-cutover.enabled ]]; then
  echo "    coordinated health-env cutover marker present"
  install -m 0644     deploy/capsrv3/systemd/tracer-health-check.health-env.service     /etc/systemd/system/tracer-health-check.service
else
  install -m 0644     deploy/capsrv3/systemd/tracer-health-check.service     /etc/systemd/system/tracer-health-check.service
fi
systemctl daemon-reload

echo "==> Validating systemd units"
systemd-analyze verify /etc/systemd/system/tracer-api.service
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.service
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.timer
systemd-analyze verify /etc/systemd/system/tracer-health-check.service
systemd-analyze verify /etc/systemd/system/tracer-health-check.timer

echo "==> Restarting API"
systemctl restart tracer-api.service

echo "==> Waiting for API readiness"
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/api/v2/status >/tmp/tracer-api-status.json; then
    break
  fi
  sleep 1
done

curl -fsS http://127.0.0.1:8000/api/v2/status | python3 -m json.tool

echo "==> Refreshing production health snapshot"
# warning/critical health intentionally returns a non-zero service exit status,
# but still writes the authoritative JSON snapshot before exiting.
systemctl start tracer-health-check.service || true
curl -fsS http://127.0.0.1:8000/api/v2/health | python3 -m json.tool

echo "==> Deployment complete at commit"
as_tracer git rev-parse HEAD
