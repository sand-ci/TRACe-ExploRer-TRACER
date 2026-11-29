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
