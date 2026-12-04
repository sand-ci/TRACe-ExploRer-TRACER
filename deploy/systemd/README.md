# TRACER edge worker systemd deployment

These units currently support the validation deployment and are the basis for the production deployment on `capsrv3.aglt2.org`.

The canonical production application host is `capsrv3.aglt2.org`. The historical `umansb` deployment is a validation bridge and should be retired after the `capsrv3` cutover passes acceptance checks.

The checked-in units currently use this checkout path; create the same path on `capsrv3.aglt2.org` or update all unit paths consistently before deployment:

```text
/root/ansible/playbooks/TRACe-ExploRer-TRACER/topology-analyzer
```

If TRACER moves to a different install location or service account, update the unit before deployment.

## 1. Install environment file

```bash
install -d -m 0750 /etc/tracer
install -m 0600 deploy/systemd/edge-worker.env.example /etc/tracer/edge-worker.env
vi /etc/tracer/edge-worker.env
```

Do not commit credentials.

## 2. Initialize the durable checkpoint

The worker must start from an explicitly chosen raw `ingest_timestamp` boundary.

After the 2026-11-29 production validation, the known-good temporary checkpoint was:

```text
2026-11-29T18:17:00.000000Z
```

To promote that already-validated checkpoint on the same host:

```bash
install -d -m 0750 /var/lib/tracer
install -m 0600 /tmp/tracer-edge-worker-validation.json \
  /var/lib/tracer/tracer-edge-worker.json
```

Verify:

```bash
cat /var/lib/tracer/tracer-edge-worker.json
```

Expected structure:

```json
{
  "in_progress": null,
  "version": 1,
  "watermark": "2026-11-29T18:17:00.000000Z"
}
```

Do not manufacture or move the watermark forward unless the corresponding raw-ingest interval has already been processed.

## 3. Install the units

```bash
install -m 0644 deploy/systemd/tracer-edge-worker.service /etc/systemd/system/
install -m 0644 deploy/systemd/tracer-edge-worker.timer /etc/systemd/system/
systemctl daemon-reload
```

Validate before enabling:

```bash
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.service
systemd-analyze verify /etc/systemd/system/tracer-edge-worker.timer
systemctl cat tracer-edge-worker.service
systemctl cat tracer-edge-worker.timer
```

## 4. Run one managed invocation manually

```bash
systemctl start tracer-edge-worker.service
systemctl status tracer-edge-worker.service --no-pager
journalctl -u tracer-edge-worker.service -n 100 --no-pager
cat /var/lib/tracer/tracer-edge-worker.json
```

A successful oneshot service normally ends in `inactive (dead)` with a zero exit status. Confirm the watermark advanced and `in_progress` is null.

## 5. Enable the timer

Only after the manual managed invocation succeeds:

```bash
systemctl enable --now tracer-edge-worker.timer
systemctl list-timers tracer-edge-worker.timer
```

The timer waits one minute after the previous service invocation becomes inactive, avoiding overlapping service processes. The worker also retains its own file lock as a second line of defense.

## 6. Monitor

```bash
systemctl status tracer-edge-worker.timer --no-pager
journalctl -u tracer-edge-worker.service --since '1 hour ago' --no-pager
cat /var/lib/tracer/tracer-edge-worker.json
```

The worker prints structured JSON for each run. Any non-zero exit status, non-empty `in_progress`, or rollover-guard error requires operator review.

## Rollover guard

If an interval is only partially written and the observation data stream rolls over before retry, the worker refuses to replay that interval into the new backing index. This is deliberate: deterministic IDs do not deduplicate across data-stream backing-index generations.

Resolve that condition manually rather than deleting or advancing the state file blindly.

## Credentials

The first deployment can use the currently validated Elasticsearch development credential from `/etc/tracer/edge-worker.env`. The production target remains a dedicated minimally privileged service identity or API key.

## 7. Production health check

The `tracer-health-check` command combines the worker checkpoint, worker timer, Elasticsearch transform, and optional FastAPI checks into one structured JSON result.

Default thresholds are based on the 2026-11-29 steady-state production baseline:

```text
worker watermark lag:
  warning   >= 240 seconds
  critical  >= 600 seconds

transform checkpoint lag:
  warning   >= 300 seconds
  critical  >= 900 seconds

topology API latency:
  warning   >= 1 second
  critical  >= 5 seconds
```

The check is also critical when:

- the worker timer is inactive
- the worker has a persisted `in_progress` interval while its service is not
  running (a oneshot run reads `activating`, which counts as running; so do
  `active`, `deactivating` and `reloading`)
- the transform is not `started`
- transform health is not `green`
- transform index/search failure counters are non-zero
- the API status request fails or reports a required index missing
- the representative topology request fails

Exit codes are monitoring-friendly:

```text
0  healthy
1  warning
2  critical
```

Run it manually after installing the current editable package:

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER/topology-analyzer
source .venv/bin/activate
python -m pip install -e .
tracer-health-check
```

If `TRACER_API_URL=http://127.0.0.1:8000` is present in `/etc/tracer/edge-worker.env`, the check also calls:

```text
GET /api/v2/status
GET /api/v2/topology?start=now-1h&end=now&coverage=90
```

Install and validate the managed health units:

```bash
install -m 0644 deploy/systemd/tracer-health-check.service /etc/systemd/system/
install -m 0644 deploy/systemd/tracer-health-check.timer /etc/systemd/system/
systemctl daemon-reload

systemd-analyze verify /etc/systemd/system/tracer-health-check.service
systemd-analyze verify /etc/systemd/system/tracer-health-check.timer

systemctl start tracer-health-check.service
systemctl status tracer-health-check.service --no-pager
journalctl -u tracer-health-check.service -n 100 --no-pager
```

Only after the manual health check is satisfactory:

```bash
systemctl enable --now tracer-health-check.timer
systemctl list-timers tracer-health-check.timer
```

The timer runs every five minutes. It records health in journald but deliberately does not hard-code an email, paging, or monitoring vendor. External monitoring can consume the command exit code or journal output once the notification destination is chosen.



## 8. Managed TRACER v2 API service

The FastAPI process must be managed by systemd. A manually started Uvicorn process can remain bound to port 8000 after a repository update and continue serving stale application code even after `git pull` and `pip install -e .`.
The managed unit uses:

```text
WorkingDirectory=/root/ansible/playbooks/TRACe-ExploRer-TRACER/backend-v2
ExecStart=/root/ansible/playbooks/TRACe-ExploRer-TRACER/backend-v2/.venv/bin/uvicorn tracer_api.main:app --host 127.0.0.1 --port 8000 --workers 1
EnvironmentFile=/etc/tracer/api.env
```

The local-only bind is intentional. On `capsrv3.aglt2.org`, external exposure should be handled by the production reverse proxy/TLS layer; port 8000 should remain loopback-only.

### Install the API environment file

```bash
install -d -m 0750 /etc/tracer
install -m 0600 deploy/systemd/api.env.example /etc/tracer/api.env
vi /etc/tracer/api.env
```

Do not commit credentials.

### Update the API checkout and virtual environment

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER
git pull --ff-only

cd backend-v2
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
deactivate
```

### Identify any existing process on port 8000

Before installing the managed service, inspect the existing listener:

```bash
ss -ltnp 'sport = :8000'
```

If a manually started Uvicorn process is present, inspect its PID and command before stopping it:

```bash
ps -fp <pid>
```

Stop only the confirmed stale API process:

```bash
kill -TERM <pid>
```

Then verify port 8000 is free:

```bash
ss -ltnp 'sport = :8000'
```

Do not use a broad `pkill uvicorn` because other unrelated Uvicorn services may exist on the host.

### Install and verify the unit

```bash
install -m 0644 deploy/systemd/tracer-api.service /etc/systemd/system/
systemctl daemon-reload

systemd-analyze verify /etc/systemd/system/tracer-api.service
systemctl cat tracer-api.service
```

### Start and validate

```bash
systemctl start tracer-api.service
systemctl status tracer-api.service --no-pager
journalctl -u tracer-api.service -n 100 --no-pager
```

Verify the service responds with the current API:

```bash
curl -fsS http://127.0.0.1:8000/api/v2/status
curl -fsS 'http://127.0.0.1:8000/api/v2/topology?start=now-1h&end=now&coverage=90'
```

After PR #99 or later is deployed, also verify the drill-down endpoints are present:

```bash
curl -fsS 'http://127.0.0.1:8000/api/v2/routes?start=now-1h&end=now&src=<known-source>'
curl -fsS 'http://127.0.0.1:8000/api/v2/traces?start=now-1h&end=now&src=<known-source>'
```

Use real recent selectors in place of `<known-source>`.

### Enable on boot

Only after manual validation succeeds:

```bash
systemctl enable tracer-api.service
```

### Deployment procedure after future code updates

For backend-v2 changes:

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER
git pull --ff-only

cd backend-v2
source .venv/bin/activate
python -m pip install -e .
deactivate

systemctl restart tracer-api.service
systemctl status tracer-api.service --no-pager
curl -fsS http://127.0.0.1:8000/api/v2/status
```

A successful repository update is not considered deployed until the managed API service has been restarted and its health endpoint has been verified.

### Health-check integration

Keep this entry in `/etc/tracer/edge-worker.env`:

```text
TRACER_API_URL=http://127.0.0.1:8000
```

The existing `tracer-health-check` timer will then validate both `/api/v2/status` and a representative topology request every five minutes.

### Production benchmark evidence

The route drill-down benchmark on `umansb` completed successfully for a representative high-traffic one-hour edge:

```text
limit 25:
  page 1 median  0.068 s
  page 2 median  0.087 s
  maximum        0.126 s
  response       about 10.3 KB/page
  cursor         present

limit 50:
  median         about 0.07 s
  response       about 20 KB/page
```

This clears the route-query decision gate for continuing with bounded trace drill-down. The result does not remove the need to benchmark the raw trace-detail lookup separately.


## 9. Optional same-origin frontend serving

For production validation before a reverse proxy/TLS layer is chosen, the managed FastAPI service can serve the built React frontend at the same origin as the API.

This mode is **optional** and disabled unless `TRACER_FRONTEND_DIST` is set.

### Build the frontend

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER/frontend-v2
npm install
npm run build
```

Verify the build exists:

```bash
test -f dist/index.html
find dist -maxdepth 2 -type f | head
```

### Enable same-origin serving

Add this to `/etc/tracer/api.env`:

```text
TRACER_FRONTEND_DIST=/root/ansible/playbooks/TRACe-ExploRer-TRACER/frontend-v2/dist
```

The API process validates this path at startup. If the directory or `index.html` is missing, startup fails instead of silently serving a broken frontend.

Restart and verify:

```bash
systemctl restart tracer-api.service
systemctl status tracer-api.service --no-pager
journalctl -u tracer-api.service -n 100 --no-pager

curl -fsS http://127.0.0.1:8000/ | head
curl -fsS http://127.0.0.1:8000/api/v2/status
```

API routes are registered before the frontend catch-all mount, so `/api/v2/*` continues to resolve to FastAPI handlers.

### Browser validation without exposing a new public port
The managed service remains intentionally bound to `127.0.0.1:8000`.

From a workstation with SSH access to `umansb`:

```bash
ssh -L 8000:127.0.0.1:8000 capsrv3.aglt2.org
```

Then open:

```text
http://127.0.0.1:8000/
```

This provides a same-origin browser path for validating the real frontend and API without adding nginx/Apache or opening port 8000 publicly.

Recommended production validation sequence:

1. load a recent one-hour 90% topology;
2. confirm Sigma renders the expected graph;
3. select a representative high-traffic edge;
4. load route page 1 and cursor continuation;
5. select a canonical route and load trace summaries;
6. exercise trace cursor continuation when available;
7. select a recent trace and inspect raw TTL/ASN/Source RTT detail;
8. verify gap relationships and incomplete-trace semantics;
9. run the live renderer benchmark against `http://127.0.0.1:8000/` through the tunnel.

### Deploy future frontend updates

A frontend code update is not deployed merely by pulling the repository. Rebuild `dist` and restart the API service so startup revalidates the configured build directory:

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER
git pull --ff-only

cd frontend-v2
npm install
npm run build

systemctl restart tracer-api.service
systemctl status tracer-api.service --no-pager
curl -fsS http://127.0.0.1:8000/ >/dev/null
curl -fsS http://127.0.0.1:8000/api/v2/status >/dev/null
```

This same-origin mode is a validation/deployment bridge. The longer-term production milestone still calls for an explicit reverse proxy/TLS configuration and a dedicated service identity.

## 10. `capsrv3.aglt2.org` production acceptance

Before public cutover, validate the same fixed time window repeatedly from `capsrv3.aglt2.org` so the WAN path to UChicago Elasticsearch is measured rather than assumed. At minimum verify:

- managed worker ingestion throughput and watermark lag;
- one-minute transform health/checkpoint lag in Elasticsearch;
- 24-hour router-rollup topology latency;
- ASN-observation and gap-observation topology latency;
- frontend/API restart behavior;
- temporary Elasticsearch/network interruption and recovery;
- reverse-proxy TLS exposure while FastAPI remains loopback-only;
- CheckMK consumption of `tracer-health-check` status and exit codes.

Cut over only after these checks pass. Once `capsrv3.aglt2.org` is the active service, retire the `umansb` validation deployment to avoid two independently running application workers.
