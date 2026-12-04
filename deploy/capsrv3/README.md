# TRACER v2 production deployment on capsrv3.aglt2.org

`capsrv3.aglt2.org` is the canonical TRACER v2 **DevOps and runtime host**. The canonical public service URL is `https://tracer.aglt2.org/`. UChicago
Elasticsearch remains the authoritative/derived data service and the
Elasticsearch transform remains in-cluster.

All ongoing TRACER v2 build, test, deployment, runtime, monitoring, and
operational validation work belongs on `capsrv3`. `umansb` is used only for the
one-time worker-checkpoint transfer during migration and is then retired from
TRACER v2 operations.

This runbook deliberately separates **application/WAN validation** from the
**edge-worker cutover**. Do not run edge workers concurrently on `umansb` and
`capsrv3`.

## 1. Host layout

Production checkout:

```text
/opt/tracer/TRACe-ExploRer-TRACER
```

Runtime identities and state:

```text
service account: tracer
API bind:        127.0.0.1:8000
API env:         /etc/tracer/api.env
worker env:      /etc/tracer/edge-worker.env
health env:      /etc/tracer/health.env (staged; not active until coordinated CheckMK cutover)
worker state:    /var/lib/tracer/tracer-edge-worker.json
health snapshot:  /var/lib/tracer/tracer-health.json
```

Create the service account and checkout:

```bash
useradd --system --create-home --home-dir /opt/tracer --shell /sbin/nologin tracer
install -d -o tracer -g tracer -m 0755 /opt/tracer

sudo -u tracer git clone https://github.com/sand-ci/TRACe-ExploRer-TRACER.git \
  /opt/tracer/TRACe-ExploRer-TRACER
```

## 2. Establish the DevOps checkout and build toolchain

This checkout is the canonical operational checkout for TRACER v2 after migration.
See `deploy/capsrv3/DEVOPS.md` for the normal branch/PR/deploy workflow.

## 3. Build backend, analyzer, and frontend

```bash
cd /opt/tracer/TRACe-ExploRer-TRACER

# Python 3.12 (dnf install python3.12 python3.12-pip). The system python3 stays 3.9.
# Environments live in .venv-py312; .venv is a relative symlink to it, which is the
# path every systemd unit, deploy-master.sh and the CheckMK check use. Never rename
# .venv-py312: venv scripts hard-code their real directory.
for v in backend-v2 topology-analyzer; do
  sudo -u tracer python3.12 -m venv "$v/.venv-py312"
  sudo -u tracer ln -s .venv-py312 "$v/.venv"
  sudo -u tracer "$v/.venv/bin/python" -m pip install -U pip
done
sudo -u tracer backend-v2/.venv/bin/python -m pip install -e backend-v2
sudo -u tracer topology-analyzer/.venv/bin/python -m pip install -e topology-analyzer

cd frontend-v2
sudo -u tracer npm ci
sudo -u tracer npm run build
```

Node.js must satisfy the frontend requirement in `frontend-v2/package.json`.

## 4. Install environment files

```bash
install -d -m 0750 /etc/tracer
install -m 0600 deploy/capsrv3/api.env.example /etc/tracer/api.env
install -m 0600 deploy/capsrv3/edge-worker.env.example /etc/tracer/edge-worker.env
# Stage only; do not switch tracer-health-check.service yet:
install -m 0600 deploy/capsrv3/health.env.example /etc/tracer/health.env
```

Edit the API and worker files with their component-specific production Elasticsearch credentials/API keys. The health file may be staged with the `tracer-health` credential, but the running health service must remain on its current env until the checked-in systemd unit and the AGLT2 Ansible CheckMK wrapper are changed together. Do not commit credentials.

The API defaults are intentionally:

```text
TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE=10000
TRACER_ASN_COMPOSITE_PAGE_SIZE=1000
```

## 5. Install API only first

Install the production units:

```bash
install -m 0644 deploy/capsrv3/systemd/tracer-api.service /etc/systemd/system/
install -m 0644 deploy/capsrv3/systemd/tracer-edge-worker.service /etc/systemd/system/
install -m 0644 deploy/capsrv3/systemd/tracer-edge-worker.timer /etc/systemd/system/
install -m 0644 deploy/capsrv3/systemd/tracer-health-check.service /etc/systemd/system/
install -m 0644 deploy/capsrv3/systemd/tracer-health-check.timer /etc/systemd/system/

systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/tracer-api.service
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.service
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.timer
systemd-analyze verify /etc/systemd/system/tracer-health-check.service
systemd-analyze verify /etc/systemd/system/tracer-health-check.timer
```

Start **only the API** at this stage:

```bash
systemctl enable --now tracer-api.service
systemctl status tracer-api.service --no-pager
curl -fsS http://127.0.0.1:8000/api/v2/status | python3 -m json.tool
```

Do not enable `tracer-edge-worker.timer` yet.

## 6. WAN-path benchmark before worker cutover

Use the same fixed window used on `umansb`:

```bash
cd /opt/tracer/TRACe-ExploRer-TRACER/backend-v2
source .venv/bin/activate

export BENCHMARK_END=2026-11-30T18:59:00Z

python -m tracer_api.composite_benchmark \
  --base-url http://127.0.0.1:8000 \
  --end "$BENCHMARK_END" \
  --window 24h \
  --page-sizes 1000,2000,5000,10000 \
  --rounds 3 \
  --output /tmp/tracer-composite-page-benchmark-capsrv3.json
```

Also verify the automatic defaults:

```bash
curl -fsS \
  'http://127.0.0.1:8000/api/v2/topology?start=2026-11-30T18:59:00Z||-24h&end=2026-11-30T18:59:00Z&coverage=90' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["diagnostics"])'

curl -fsS \
  'http://127.0.0.1:8000/api/v2/topology?start=2026-11-30T18:59:00Z||-24h&end=2026-11-30T18:59:00Z&coverage=90&include_gaps=true' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["diagnostics"])'

curl -fsS \
  'http://127.0.0.1:8000/api/v2/topology/asn?start=2026-11-30T18:59:00Z||-24h&end=2026-11-30T18:59:00Z&coverage=90' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["diagnostics"])'
```

Expected page sizes are 10000, 10000, and 1000 respectively.

Compare `capsrv3` with the established `umansb` baseline as historical evidence. `capsrv3` remains the target platform; if WAN performance is unacceptable, fix or tune the `capsrv3` deployment rather than reverting ongoing TRACER v2 operations to `umansb`.

## 7. Frontend and reverse proxy

The API serves the built frontend from:

```text
TRACER_FRONTEND_DIST=/opt/tracer/TRACe-ExploRer-TRACER/frontend-v2/dist
```

The example nginx configuration is in `deploy/capsrv3/nginx/tracer.conf`.
The public service name is `tracer.aglt2.org`; `capsrv3.aglt2.org` is the machine name and should redirect to the canonical service URL.
Obtain/install the AGLT2-approved certificate covering both names first, adjust certificate paths
if needed, then enable the configuration and validate with:

```bash
nginx -t
systemctl reload nginx
curl -fsS https://tracer.aglt2.org/api/v2/status | python3 -m json.tool
```

FastAPI remains bound to loopback; only nginx should be externally reachable.

## 8. Controlled edge-worker handoff

Only after API/frontend/WAN validation succeeds:

On `umansb`:

```bash
systemctl disable --now tracer-edge-worker.timer
systemctl is-active tracer-edge-worker.service
cat /var/lib/tracer/tracer-edge-worker.json
```

Wait for any active one-shot worker invocation to finish. Confirm
`in_progress` is null. Then securely copy the exact state file to
`capsrv3` without editing the watermark:

```bash
scp /var/lib/tracer/tracer-edge-worker.json \
  root@capsrv3.aglt2.org:/tmp/tracer-edge-worker.json
```

On `capsrv3`:

```bash
install -d -o tracer -g tracer -m 0750 /var/lib/tracer
install -o tracer -g tracer -m 0600 /tmp/tracer-edge-worker.json \
  /var/lib/tracer/tracer-edge-worker.json

cat /var/lib/tracer/tracer-edge-worker.json
systemctl start tracer-edge-worker.service
systemctl status tracer-edge-worker.service --no-pager
journalctl -u tracer-edge-worker.service -n 100 --no-pager
cat /var/lib/tracer/tracer-edge-worker.json
```

Confirm the watermark advanced and `in_progress` is null. Then:

```bash
systemctl enable --now tracer-edge-worker.timer
systemctl list-timers tracer-edge-worker.timer
```

Do not re-enable the `umansb` worker after this point. If the cutover exposes a problem, repair the `capsrv3` deployment and reconcile its checkpoint rather than restoring `umansb` as the operating platform.

## 9. Health monitoring

Validate locally:

```bash
systemctl start tracer-health-check.service
systemctl status tracer-health-check.service --no-pager
journalctl -u tracer-health-check.service -n 100 --no-pager
cat /var/lib/tracer/tracer-health.json | python3 -m json.tool
curl -fsS http://127.0.0.1:8000/api/v2/health | python3 -m json.tool
```

Then enable the five-minute timer:

```bash
systemctl enable --now tracer-health-check.timer
systemctl list-timers tracer-health-check.timer
```

The health service atomically writes the same structured result consumed by monitoring to
`/var/lib/tracer/tracer-health.json`. FastAPI exposes that read-only snapshot at
`/api/v2/health`; snapshots older than 660 seconds are returned as `unknown`
while preserving the last reported status for diagnosis.

The `worker_state` check reports the worker unit's systemd state as
`worker_service_state`. `tracer-edge-worker.service` is `Type=oneshot`, so it
reads `activating` for the whole of each run; an `in_progress` interval is
critical only when the unit is not running (for example `inactive` or `failed`).

Connect the command/exit status to AGLT2 CheckMK after verifying the local
health result. Exit status is 0 healthy, 1 warning, 2 critical.

Current production note: the CheckMK local check is managed by AGLT2 Ansible/SVN r1832 and is discovered on the OMD site. Public TCP/80 and TCP/443 nftables access is managed by AGLT2 Ansible/SVN r1831.

## 10. Cutover acceptance

Do not retire `umansb` until all are true:

- router, ASN, and gap topology return the same fixed-window topology shape;
- measured `capsrv3 -> UChicago Elasticsearch` latency is acceptable;
- API/frontend restart behavior is clean;
- worker watermark and transform remain caught up;
- temporary Elasticsearch/network interruption recovers without checkpoint corruption;
- TLS/public proxy is healthy while port 8000 remains loopback-only;
- health checks are visible in AGLT2 monitoring.

After successful cutover, disable all remaining TRACER v2 services/timers on `umansb` and remove its TRACER v2 validation deployment. Future builds, tests, deployments, benchmarks, runtime operations, and monitoring are performed from `capsrv3`.


## 11. Normal post-cutover deployment workflow

After the one-time migration is complete, deploy merged `master` only from
`capsrv3`:

```bash
sudo bash /opt/tracer/TRACe-ExploRer-TRACER/deploy/capsrv3/bin/deploy-master.sh
```

The script fast-forwards from GitHub, runs backend and analyzer unit tests,
builds the frontend, validates systemd units, restarts the API, and verifies
the local status endpoint. It intentionally does not modify the worker
checkpoint or timer.

Do not use `umansb` for routine TRACER v2 deployment or validation.


## Elasticsearch production identities

The target least-privilege model is documented in
[`elasticsearch-roles/README.md`](elasticsearch-roles/README.md) with checked-in
role descriptors for:

- `tracer-worker`;
- `tracer-api`;
- `tracer-health`;
- `tracer-transform-owner`.

The role-definition PR is intentionally non-disruptive. Live credentials remain
unchanged until the new identities have been created, checked with
`/_security/user/_has_privileges`, and cut over one service at a time.


### Verify candidate Elasticsearch identities

Before replacing any live credential, load only that candidate credential into
the shell and run:

```bash
bash deploy/capsrv3/bin/verify-es-identity.sh worker
bash deploy/capsrv3/bin/verify-es-identity.sh api
bash deploy/capsrv3/bin/verify-es-identity.sh health
bash deploy/capsrv3/bin/verify-es-identity.sh transform-owner
```

Each invocation must report `has_all_requested: true`. The helper only queries
Elasticsearch authorization; it does not modify roles, users, API keys, indices,
transforms, or service configuration.


### Reversible API/worker credential cutover

After a candidate identity passes `verify-es-identity.sh`, use the guarded helper
to replace exactly one runtime credential:

```bash
# Example candidate files are root-owned 0600 files prepared outside the repo.
bash deploy/capsrv3/bin/cutover-es-runtime-identity.sh \
  api /root/tracer-api.env.candidate

bash deploy/capsrv3/bin/cutover-es-runtime-identity.sh \
  worker /root/tracer-worker.env.candidate
```

The helper:

- verifies the candidate identity before touching the live env;
- creates a timestamped backup of the current env;
- for API, restarts FastAPI and validates status/router/ASN topology;
- for worker, stops the timer, waits for any running one-shot to finish,
  refuses cutover if the checkpoint has `in_progress`, runs one controlled
  worker invocation, verifies the checkpoint, then restores the timer;
- automatically restores the previous env on any failure.

The helper intentionally refuses `health` and `transform-owner`. Those require
their coordinated procedures and must not be treated as ordinary runtime env
swaps.

After a successful cutover, retain the timestamped backup until the component has
remained healthy through at least one normal monitoring/worker interval. Then
remove obsolete candidate/backup secret files according to local credential
handling policy.


### Transform-owner authorization handoff

The transform credential is not a runtime env-file swap. Elasticsearch stores the
roles of the identity that most recently creates or updates a transform, so use
the guarded helper:

```bash
# Read-only verification/inspection:
bash deploy/capsrv3/bin/handoff-es-transform-owner.sh \
  --candidate /root/tracer-transform-owner.env.candidate

# Apply only after reviewing the dry-run output:
bash deploy/capsrv3/bin/handoff-es-transform-owner.sh \
  --candidate /root/tracer-transform-owner.env.candidate \
  --apply
```

The apply path refuses to proceed unless the transform is already
`started`/`green`, performs only a description update, verifies the resulting
stored authorization and transform health, and writes a timestamped audit snapshot
under `/var/lib/tracer/`.

After the handoff, wait for the next checkpoint to advance and verify:

```bash
systemctl start tracer-health-check.service || true
curl -fsS http://127.0.0.1:8000/api/v2/health | python3 -m json.tool
```

Do not retire the previous broad credential until the transform has advanced a
checkpoint with zero index/search failures.


### Coordinated health credential cutover

Do not switch the health systemd unit before the AGLT2 Ansible-managed CheckMK
wrapper has been changed and applied to use `/etc/tracer/health.env`.

After the CheckMK wrapper is confirmed to reference the dedicated env, run:

```bash
bash deploy/capsrv3/bin/cutover-es-health-identity.sh \
  /root/tracer-health.env.candidate
```

The helper:

- verifies the `tracer-health` Elasticsearch privilege contract;
- refuses to proceed unless the installed CheckMK wrapper already references
  `/etc/tracer/health.env`;
- backs up the current health systemd unit and existing health env;
- installs the candidate env as root-owned mode 0600;
- installs the staged dedicated-health systemd unit;
- runs `tracer-health-check`;
- validates the transform/API checks did not fail because of credentials;
- executes the local CheckMK wrapper and rejects authentication/security errors;
- automatically restores the previous unit/env on failure;
- creates `/etc/tracer/health-env-cutover.enabled` only after success.

That marker is also consumed by `deploy-master.sh`. Before cutover it installs
the legacy worker-env health unit. After successful cutover it installs the
dedicated health-env unit, preventing a normal deployment from silently reverting
the coordinated change.
