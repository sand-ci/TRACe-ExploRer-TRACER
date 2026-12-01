# TRACER v2 DevOps model on capsrv3.aglt2.org

`capsrv3.aglt2.org` is the canonical **DevOps and runtime host** for TRACER v2. The canonical public service URL is `https://tracer.aglt2.org/`.

GitHub remains the source-of-truth repository. UChicago Elasticsearch remains the authoritative data/derived-data service. Operational execution moves off `umansb`.

## Responsibilities of capsrv3

`capsrv3` owns:

- the canonical operational checkout of the TRACER v2 repository;
- Python virtual environments for the API and topology analyzer;
- frontend dependency installation and production builds;
- pre-deployment unit tests;
- deployment of merged `master`;
- FastAPI runtime;
- React frontend artifacts;
- edge-observation worker and durable checkpoint;
- health-check execution;
- nginx/TLS termination for `tracer.aglt2.org` (with `capsrv3.aglt2.org` retained as the machine name and redirect source);
- CheckMK integration;
- fixed-window performance validation and operational diagnostics.

`umansb` is not a development, deployment, fallback, or standby platform after cutover. Its only remaining migration role is to supply the final worker checkpoint. After the checkpoint handoff, all TRACER v2 services there must remain disabled.

## Source and deployment flow

```text
developer / GitHub PR
        |
        v
sand-ci/TRACe-ExploRer-TRACER master
        |
        | deploy after merge
        v
capsrv3.aglt2.org
  /opt/tracer/TRACe-ExploRer-TRACER
        |
        +--> backend tests
        +--> topology-analyzer tests
        +--> frontend build
        +--> systemd unit validation
        +--> FastAPI restart + status check
        |
        +--> tracer-edge-worker.timer
        +--> tracer-health-check.timer
        +--> nginx/TLS
        +--> CheckMK
        |
        v
UChicago Elasticsearch
```

## Standard deployment

The normal deployment command is:

```bash
sudo bash /opt/tracer/TRACe-ExploRer-TRACER/deploy/capsrv3/bin/deploy-master.sh
```

The script:

1. fast-forwards the operational checkout from GitHub `master`;
2. installs the backend with test dependencies;
3. runs backend unit tests;
4. installs the topology analyzer;
5. runs topology-analyzer unit tests;
6. installs/builds the frontend;
7. verifies the installed systemd units;
8. restarts only the FastAPI service;
9. verifies `/api/v2/status`.

The script deliberately does **not** manipulate the worker timer or checkpoint. Application deployment and ingestion ownership are separate concerns.

## Development workflow

Normal code development remains branch/PR based:

1. create a feature branch;
2. implement and test;
3. open a PR;
4. merge into `master`;
5. deploy merged `master` on `capsrv3`;
6. run live validation on `capsrv3`.

Do not use `umansb` for new TRACER v2 development, deployment, benchmarking, or operational validation after cutover.

## Operational rule

All future production evidence should be collected from `capsrv3`. Historical `umansb` results remain valid as pre-cutover baselines, but they are not the continuing execution environment.

## Production infrastructure notes

- Public service name: `tracer.aglt2.org` (CNAME to `capsrv3.aglt2.org`).
- TLS certificate: Let's Encrypt certificate covering both `tracer.aglt2.org` and `capsrv3.aglt2.org`.
- AGLT2 nftables access for public TCP/80 and TCP/443 is managed by Ansible/SVN revision r1831.
- The CheckMK local health check for TRACER v2 is managed by Ansible/SVN revision r1832 and is discovered on the AGLT2 OMD site.
- SSH/Ansible management uses the private/internal host path; do not assume the public FQDN accepts SSH.


## Elasticsearch least privilege

Production Elasticsearch identities are intentionally split by component. Role
descriptors and the staged cutover procedure live in
[`elasticsearch-roles/`](elasticsearch-roles/README.md).

Do not replace a working production credential merely because a role descriptor
has been merged. Create and verify the new identities first, then cut over the
worker and API independently. The health credential requires a coordinated
systemd + AGLT2 CheckMK change because both currently inherit the worker env.


Candidate identities can be checked without changing production by running
`deploy/capsrv3/bin/verify-es-identity.sh <role>` with exactly one candidate
credential loaded in the shell. The dedicated
`deploy/capsrv3/health.env.example` is staged for the eventual coordinated
systemd/CheckMK health-credential cutover; merging it does not change the live
health service.


For the API and worker only, the checked-in
`deploy/capsrv3/bin/cutover-es-runtime-identity.sh` provides a reversible
credential switch after privilege verification. It deliberately does not support
health or transform-owner cutover.


The transform-owner authorization handoff uses
`deploy/capsrv3/bin/handoff-es-transform-owner.sh`. It is intentionally separate
from runtime env cutover because Elasticsearch stores the updater's authorization
inside the transform configuration. Always dry-run first, then use `--apply`
only with a verified candidate identity.


The dedicated `tracer-health` identity is gated by a coordinated cutover.
Repository support alone does not activate it. First change/apply the AGLT2
Ansible CheckMK wrapper to source `/etc/tracer/health.env`, then run
`deploy/capsrv3/bin/cutover-es-health-identity.sh`. A successful cutover writes
`/etc/tracer/health-env-cutover.enabled`, which tells future deployments to
preserve the dedicated health-env systemd unit.
