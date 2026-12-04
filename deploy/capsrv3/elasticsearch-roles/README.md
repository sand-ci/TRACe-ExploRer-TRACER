# TRACER v2 Elasticsearch least-privilege roles

These role descriptors define the intended production Elasticsearch privilege
boundaries for the TRACER v2 runtime on `capsrv3.aglt2.org`.

They are **role definitions, not credentials**. Do not commit passwords, API keys,
or generated secret material here.

## Runtime identities

### `tracer-worker`

Used only by `tracer-edge-worker.service`.

Required operations:

- read raw `ps_trace-*` traceroutes;
- resolve the current backing index for `tracer-edge-observations`;
- create normalized edge-observation documents.

Role descriptor: [tracer-worker.json](tracer-worker.json)

It intentionally has no transform-management privilege and no write privilege on
`tracer-edges-1m`.

### `tracer-api`

Used only by `tracer-api.service`.

Required operations:

- read raw traceroutes for authoritative trace detail;
- read edge observations for filtered/gap/ASN queries;
- read one-minute rollups for normal router topology;
- read `ps_asns` (ASN -> holder name) for `/api/v2/asn/labels`; without it the
  API falls back to the slower external RIPEstat lookup;
- inspect index existence/metadata for `/api/v2/status`. The role deliberately has
  no cluster `monitor` privilege, so under it `/status` reports the cluster name
  and version as null with `"cluster_info": "not_permitted"`; that is expected and
  the health check still treats it as healthy.

Role descriptor: [tracer-api.json](tracer-api.json)

It is intentionally read-only.

### `tracer-health`

Intended for the direct Elasticsearch portion of
`tracer-health-check.service`.

The health command reads transform statistics directly from Elasticsearch, while
its API/status/topology checks go through localhost FastAPI and therefore use the
API service's own Elasticsearch identity.

Role descriptor: [tracer-health.json](tracer-health.json)

The intended role has only the cluster-level `monitor_transform` privilege and no
direct index privileges.

**Current deployment note:** the managed health service and the AGLT2 CheckMK
wrapper still inherit `/etc/tracer/edge-worker.env`. Do not switch the health
credential independently until both the checked-in systemd unit and the
Ansible-managed CheckMK wrapper are changed together.

### `tracer-transform-owner`

Administrative/runtime identity used to create or update the
`tracer-edges-1m` continuous transform.

Role descriptor:
[tracer-transform-owner.json](tracer-transform-owner.json)

Elasticsearch transforms remember the roles held by the user that created or last
updated the transform. After this identity exists, update the existing transform
while authenticated as `tracer-transform-owner` so its stored authorization is
replaced by the intended least-privilege role.

The role includes destination `manage` and `delete` because the continuous transform has a seven-day retention policy and must manage/delete expired destination documents.

## Recommended cutover sequence

Do not replace the current working credential until all new identities have been
created and verified.

1. Create the four roles from the JSON files in this directory.
2. Create users or API keys bound to the appropriate roles.
3. Verify each identity with `/_security/user/_has_privileges`.
4. Cut over the API or worker independently with
   `deploy/capsrv3/bin/cutover-es-runtime-identity.sh`; the helper verifies the
   candidate, backs up the current env, validates the component, and rolls back
   automatically on failure.
5. Verify:
   - worker one-shot succeeds and leaves an idle checkpoint with a valid watermark;
   - `/api/v2/status`, router topology, and ASN topology succeed under the API
     identity; raw/route/trace read privilege is independently guaranteed by the
     pre-cutover `_has_privileges` check.
7. Hand off the transform authorization with
   `deploy/capsrv3/bin/handoff-es-transform-owner.sh`. Run it once without
   `--apply` to verify privileges and inspect current authorization/stats, then
   rerun with `--apply`. Confirm it remains started/green and advances
   checkpoints without index/search failures.
8. Update the AGLT2 Ansible-managed CheckMK wrapper so it sources
   `/etc/tracer/health.env`, apply that Ansible change to capsrv3, then run
   `deploy/capsrv3/bin/cutover-es-health-identity.sh` with the verified
   `tracer-health` candidate env. The helper refuses to proceed unless the
   installed CheckMK wrapper already references the dedicated health env.
9. Re-run `tracer-health-check`, the local CheckMK wrapper, and the frontend
   health drawer validation.
10. Remove the old broad development credential from capsrv3 only after API,
    worker, transform, and health identities are all proven independently.

## Verification payloads

Use Elasticsearch's privilege API while authenticated as the identity being
tested.

### Worker

```json
{
  "cluster": [],
  "index": [
    {
      "names": ["ps_trace-*"],
      "privileges": ["read"]
    },
    {
      "names": ["tracer-edge-observations*"],
      "privileges": ["create_doc", "view_index_metadata"]
    }
  ]
}
```

### API

```json
{
  "cluster": [],
  "index": [
    {
      "names": ["ps_trace-*"],
      "privileges": ["read", "view_index_metadata"]
    },
    {
      "names": ["tracer-edge-observations*"],
      "privileges": ["read", "view_index_metadata"]
    },
    {
      "names": ["tracer-edges-1m*"],
      "privileges": ["read", "view_index_metadata"]
    }
  ]
}
```

### Health

```json
{
  "cluster": ["monitor_transform"],
  "index": []
}
```

### Transform owner

```json
{
  "cluster": ["manage_transform"],
  "index": [
    {
      "names": ["tracer-edge-observations*"],
      "privileges": ["read", "view_index_metadata"]
    },
    {
      "names": ["tracer-edges-1m*"],
      "privileges": ["create_index", "index", "manage", "read", "delete"]
    }
  ]
}
```

Every requested privilege should return `true` before the corresponding
credential is installed on capsrv3.

The checked-in helper builds the same requests:

```bash
cd /opt/tracer/TRACe-ExploRer-TRACER

# Load exactly one candidate credential into the shell, then:
bash deploy/capsrv3/bin/verify-es-identity.sh worker
bash deploy/capsrv3/bin/verify-es-identity.sh api
bash deploy/capsrv3/bin/verify-es-identity.sh health
bash deploy/capsrv3/bin/verify-es-identity.sh transform-owner
```

The helper exits non-zero unless Elasticsearch returns
`has_all_requested: true`. Run one role at a time with that role's candidate
credential; do not source multiple service env files into the same shell.

## Transform authorization handoff

After the role/user exists, prepare a root-owned mode-0600 candidate env containing
only the transform-owner Elasticsearch credential and endpoint, then run:

```bash
bash deploy/capsrv3/bin/handoff-es-transform-owner.sh \
  --candidate /root/tracer-transform-owner.env.candidate

bash deploy/capsrv3/bin/handoff-es-transform-owner.sh \
  --candidate /root/tracer-transform-owner.env.candidate \
  --apply
```

The first invocation is read-only: it verifies the candidate privilege contract,
prints the current transform authorization, and prints current transform
state/health/checkpoint/failure counters.

The `--apply` invocation performs a benign description update through the official
transform update API. Elasticsearch records the updater's authorization for
subsequent transform execution. The helper then confirms:

- stored authorization metadata is present;
- state = `started`;
- health = `green`;
- index failures = 0;
- search failures = 0.

It also writes a root-readable audit snapshot under `/var/lib/tracer/` containing
the before/update/after transform responses. Retain that evidence until at least
the next transform checkpoint has advanced and normal TRACER health remains green.

Do not grant privileges on Elasticsearch internal `.transform-internal*` indices.


## Coordinated health credential cutover

Health is the only runtime identity that spans both the TRACER repository and
AGLT2 Ansible. The systemd health service and CheckMK local wrapper must switch
to the same credential source together.

The repository contains:

- `deploy/capsrv3/health.env.example`;
- staged unit `deploy/capsrv3/systemd/tracer-health-check.health-env.service`;
- guarded helper `deploy/capsrv3/bin/cutover-es-health-identity.sh`.

Required order:

1. Create/verify the `tracer-health` identity.
2. Update the AGLT2 Ansible CheckMK wrapper to source
   `/etc/tracer/health.env`.
3. Apply that Ansible change to capsrv3.
4. Confirm the installed
   `/usr/lib/check_mk_agent/local/check_tracer` references
   `/etc/tracer/health.env`.
5. Run:

   ```bash
   bash deploy/capsrv3/bin/cutover-es-health-identity.sh \
     /root/tracer-health.env.candidate
   ```

The helper verifies the candidate privilege set, backs up the installed unit/env,
installs the dedicated env and staged health unit, runs the health service,
checks the credential-sensitive transform/API checks, executes the CheckMK local
wrapper, and rolls back automatically on failure.

On success it creates
`/etc/tracer/health-env-cutover.enabled`. Normal deployments use that marker to
preserve the dedicated health-env systemd unit. Without the marker, deployments
continue installing the legacy worker-env health unit, so merely merging this
support does not activate the new credential.
