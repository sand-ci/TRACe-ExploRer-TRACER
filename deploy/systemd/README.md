# TRACER edge worker systemd deployment

These units run the one-shot `tracer-edge-worker` command as a managed timer on the current `umansb` deployment host.

The checked-in unit intentionally uses the current deployment checkout:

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
- the worker has a persisted `in_progress` interval while its service is inactive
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

