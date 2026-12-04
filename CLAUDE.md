# TRACER v2 — notes for Claude Code sessions

TRACER (TRACe ExploRer) turns perfSONAR traceroutes (`ps_trace-*` on the UChicago
"atlas" Elasticsearch cluster) into topology and path evidence for R&E network
operators. v2 is the only application in the repository; the legacy v1
Django/React app was removed in `bbd9fed` (see git history if needed).

## Product direction

Work is driven by concrete operator use cases, not visualization features in
isolation. The primary investigation object is an ordered **site corridor**:

```text
source site -> destination site
  -> host pairs
    -> route variants (ranked by distinct-trace count)
      -> individual traceroutes -> authoritative raw trace
```

Roadmap and acceptance scenarios: `docs/TRACER_V2_SITE_TO_SITE_INVESTIGATION.md`.
The visualization should explain evidence, not just render a large graph.

## Repository layout

- `backend-v2/` — FastAPI API (`src/tracer_api/`). Python **3.12**
  (`requires-python >=3.12`; CI tests 3.12). capsrv3 runs Python 3.12.15 since
  2026-12-01 (`deploy/capsrv3/PYTHON312_MIGRATION.md`). On capsrv3 each
  package's `.venv` is a symlink to `.venv-py312`; never rename `.venv-py312`
  (venv scripts hard-code their real path). The system `python3` stays 3.9 for
  the OS and the CheckMK wrapper.
- `frontend-v2/` — React 19 + TypeScript + Sigma.js 4 / Graphology (Node >= 20.19).
  State lives in `src/App.tsx`; API calls in `src/api.ts`; types in `src/types.ts`;
  deep-link URL state and the Auto coverage rule in `src/urlState.ts`.
- `topology-analyzer/` — edge-observation worker, analyzer, Elasticsearch
  templates and the `tracer-edges-1m` transform definition.
- `deploy/capsrv3/` — canonical production deployment (systemd units, nginx,
  ES role descriptors, deploy and cutover scripts, `DEVOPS.md`).
- `deploy/systemd/` — historical `umansb` deployment notes; superseded by `deploy/capsrv3/`.
- `deploy/river-dev/` — Kubernetes (kustomize) deployment on the UChicago
  "river" cluster (`tracer.atlas-ml.org`), maintained by Ilija Vukotic and
  reconciled by FluxCD from this repository. It runs the `ivukotic/tracer` image
  from the root `Dockerfile`, which `.github/workflows/docker-image.yml` builds
  and pushes on every master push touching `backend-v2/`, `frontend-v2/` or the
  Dockerfile. That workflow then commits the new `sha-<short>` tag to `newTag`
  in `deploy/river-dev/kustomization.yaml` on master, so **merging to master
  redeploys river-dev automatically** (roll back by editing `newTag`). ES
  credentials come from a SealedSecret (`TRACER_ES_API_KEY`). Not used by capsrv3.

## Authoritative documents

- `docs/TRACER_V2_PLAN.md` — architecture, invariants, performance evidence.
- `docs/TRACER_V2_SITE_TO_SITE_INVESTIGATION.md` — product roadmap.
- `backend-v2/README.md`, `backend-v2/API_DRILLDOWN_CONTRACT.md` — API contract.
- `deploy/capsrv3/DEVOPS.md`, `deploy/capsrv3/README.md` — operations.

Some sections lag the code (for example parts of PLAN §10/§16–§19). Verify
claims against the code and `git log` before relying on them, and fix stale
docs as part of the related change.

## Data path and retention

```text
ps_trace-* (raw, authoritative)
  -> tracer-edge-observations   (edge worker; data stream; 10d retention target)
  -> tracer-edges-1m            (ES continuous transform; 7d retention)
  -> FastAPI /api/v2/*          -> React frontend
```

- The rollup keeps only observed edges grouped by minute/from_ip/to_ip/ipv6.
  Anything needing src/dest, site, gaps, ASN, routes or traces is served from
  the observation stream and is therefore limited to its retention (**10 days**
  since 2026-12-01, initially 48h; full from about 2026-12-09). The API reads the effective retention from the
  data stream lifecycle at runtime; never hard-code it.
- Observation docs carry `src`, `dest`, `ipv6`, `canonical_route_id`,
  `route_sha1`, `source_trace_id`, `from_ip/to_ip`, `from_ttl/to_ttl`,
  `ttl_delta`, `adjacency`, `missing_hops`, `from_asn/to_asn`, `to_rtt_ms`,
  `destination_reached`, and endpoint metadata `src_host/dest_host`,
  `src_site/dest_site`, `src_netsite/dest_netsite`, `src_rcsite/dest_rcsite`,
  `measurement_agent` (keywords, case-sensitive), plus `event.ingested` (the
  transform's sync field). One doc per hop observation, so trace counts must
  use distinct `source_trace_id`.

## Invariants (never violate)

- `ttl_delta == 1` is an observed adjacency; `> 1` is a gap (never drawn or
  counted as a link); `<= 0` is anomalous. Never fabricate routers for missing TTLs.
- Incomplete traces never get a last-hop -> destination edge.
- RTT is source -> hop. Never label it link latency.
- `canonical_route_id` = (src, dest, ordered (ttl, hop)); `route_sha1` is a legacy
  compatibility ID only.
- The browser never receives raw Elasticsearch results. Every query is bounded;
  caps and truncation are reported explicitly (`*_truncated`, `scan_limit`).
- Never call a route "top", "normal" or "#1" unless it is ranked by distinct-trace
  count across the whole bounded result (not one ID-ordered page).
- Raw evidence must stay reachable from every aggregate.
- Credentials come from the environment, never from source.

## Site identity

- `site_id` precedence: CRIC host -> reviewed override -> raw rcsite -> raw
  netsite -> raw site -> host -> IP. Every result exposes `identity_source`; fallbacks must never look
  like CRIC matches.
- CRIC snapshot: `backend-v2/src/tracer_api/data/cric_sites.json`, built by
  `python -m tracer_api.cric_snapshot --fetch --cacert <CERN Root CA 2 PEM>`
  (`--diff` reports drift only; see backend README). If it fails to load,
  `load_cric_bundle()` silently returns an empty bundle, so check
  `diagnostics.cric_host_mappings` after any deploy.
- Never infer a site from reverse DNS or domain suffix. Mappings CRIC lacks must
  be explicit, reviewed data with their own provenance (e.g. `override`).
- Endpoint profiles are merged by IP: older metadata-less observations for an IP
  fold into its newer metadata-bearing identity.

## Development and tests

Work in `/root/Git-Repositories/TRACe-ExploRer-TRACER`. The root `.gitignore`
covers generated artifacts (venvs, caches, `node_modules/`, `dist/`, Playwright
output). Still **never `git add -A` or `git add .`**; stage explicit paths.

`frontend-v2/package-lock.json` is tracked: CI, the Docker image and
`deploy-master.sh` install with `npm ci`. Change dependencies with
`npm install <package>` and commit the lockfile together with `package.json`.

```bash
# backend (Python 3.12; plain `python3` on capsrv3 is 3.9)
cd backend-v2 && python3.12 -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/python -m unittest discover -s tests -v

# topology analyzer
cd topology-analyzer && python3.12 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m unittest discover -s tests -v

# frontend (all specs in tests/ use mocked API routes)
cd frontend-v2 && npm ci && npm run build
npx playwright install chromium && CI=1 npm run test:renderer
```

Backend tests mock Elasticsearch (`unittest.mock`) and use FastAPI `TestClient`.
Every API change needs mocked-ES unit tests plus README/contract updates. Live
validators (`python -m tracer_api.corridor_validation` (add `--compare-split` to
cover `/corridor/compare`), `drilldown_validation`, `asn_validation`,
`benchmark`, `route_benchmark`, `composite_benchmark`) run against a deployed API
and are the pattern for new live checks.

`backend-v2/pyproject.toml` holds `opentelemetry-api<1.46` (#182): fastapi's
telemetry layer fails every request with 1.46.0. Lift it once a fastapi release
supports 1.46.

## Production (capsrv3.aglt2.org) — safety rules

- Production checkout: `/opt/tracer/TRACe-ExploRer-TRACER` (owner `tracer`).
  Config: `/etc/tracer/*.env`. Public URL `https://tracer.aglt2.org/`;
  API bound to `http://127.0.0.1:8000`.
- Treat production as **read-only** unless the user explicitly authorizes a
  deployment or service change. That covers `/opt/tracer`, systemd units/timers,
  nginx, nftables, certificates, and Elasticsearch indices, transforms and ILM.
- `/etc/tracer/*.env` contain secrets: report variable names only, never values.
- Read the production git state without changing global config:
  `git -c safe.directory=/opt/tracer/TRACe-ExploRer-TRACER -C /opt/tracer/TRACe-ExploRer-TRACER log -1`
- The edge worker timer runs code from the production checkout every minute, so
  a `git pull` there changes worker code immediately, before any restart.
- **Production state may lag GitHub master. Always inspect both repository
  master and the deployed production checkout before proposing a deployment.**
- Authorized deploys only:
  `sudo bash /opt/tracer/TRACe-ExploRer-TRACER/deploy/capsrv3/bin/deploy-master.sh`
  (pulls master as `tracer`, runs tests, builds the frontend, reinstalls the
  health-check unit (per the health-env cutover marker), restarts only
  `tracer-api`, then runs one health check; it does not touch the worker timer
  or checkpoint).
- Elasticsearch identity: the API, worker and health check still share one
  broad user (verified 2026-12-04); the least-privilege `tracer-*` cutover is
  pending (`deploy/capsrv3/elasticsearch-roles/README.md`).

## Git workflow

- Never develop on `master`. Use feature branches (`feature/...`, `fix/...`,
  `docs/...`).
- Small, scoped commits with prefixes: `api:`, `test:`, `docs:`, `frontend:`,
  `topology:`, `deploy:`, `build:`.
- Do not push, open a PR, or merge without the user's explicit approval.
  Discovery and plan reports are reviewed before implementation starts.
