# TRACER v2 DevOps model on capsrv3.aglt2.org

`capsrv3.aglt2.org` is the canonical **DevOps and runtime platform** for TRACER v2.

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
- nginx/TLS termination;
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
