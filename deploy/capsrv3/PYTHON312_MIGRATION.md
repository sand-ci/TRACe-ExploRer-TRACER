# capsrv3: migrate TRACER v2 runtimes to Python 3.12

Status: **executed on capsrv3 on 2026-12-01** (cutover 18:02 UTC at commit
`7d4ef35`). The API, edge worker and health check now run Python 3.12.15;
the old environments remain as `.venv-py39` until cleanup. Kept as the record
of the migration and as the procedure for rebuilding a host.

Lessons from the run: step C3 originally ran the health check before
re-enabling the timers, so it correctly reported `worker_timer` critical; C3
below now starts the timers first. Everything else ran as written, including
the `systemd-run -p EnvironmentFile=...` validation runs.

## Why

Since `390c4fb`, `backend-v2` and `topology-analyzer` declare
`requires-python >=3.12`, and CI tests only Python 3.12. On capsrv3 both
production virtual environments, and the only interpreter on the host, are
Python 3.9.25.

`deploy-master.sh` pulls master first and runs `pip install -e` second.
Deploying such a master today would move `/opt/tracer` to new code and then fail
at pip. The API would keep running old code, and the edge worker (an editable
install, started every minute) would start running the new source under 3.9.
**Do not run `deploy-master.sh` until this migration is complete.**

## Scope

This procedure changes **only the interpreter**:

- The code stays at the currently deployed commit (`7d4ef35`, PR #159). That
  commit supports Python 3.9+ and was tested in CI on 3.12.
- Library versions stay identical: the new environments are installed with the
  current production versions as pip constraints.
- No systemd unit, nginx, nftables, certificate, CheckMK wrapper or
  Elasticsearch change is needed.
- `/usr/bin/python3` stays 3.9. The OS (dnf) and the CheckMK wrapper
  (`#!/usr/bin/python3 -I`) keep using it.

Deploying current master (and PR #162) is a separate, later step: see Phase D.

## Design

Every consumer references the environments by path:

| Consumer | Path used |
| --- | --- |
| `tracer-api.service` | `backend-v2/.venv/bin/uvicorn` |
| `tracer-edge-worker.service` | `topology-analyzer/.venv/bin/tracer-edge-worker` |
| `tracer-health-check.service` (both variants) | `topology-analyzer/.venv/bin/tracer-health-check` |
| CheckMK `check_tracer` (every agent poll) | `topology-analyzer/.venv/bin/tracer-health-check` |
| `deploy-master.sh` | `backend-v2/.venv/bin/python`, `topology-analyzer/.venv/bin/python` |

Virtual environments cannot be renamed: their scripts hard-code the absolute
path of their own directory. The procedure therefore:

1. builds new environments **in place under their final names**
   `backend-v2/.venv-py312` and `topology-analyzer/.venv-py312` while
   production keeps running;
2. validates them, including a candidate API on `127.0.0.1:8002`;
3. at cutover, renames the old `.venv` to `.venv-py39` and makes `.venv` a
   relative symlink to `.venv-py312`.

Every path in the table keeps working through the symlink. Rollback reverses
the rename. `.venv` then stays a symlink permanently; `.venv-py312` must never
be renamed.

Expected impact during cutover:

| Component | Impact |
| --- | --- |
| Public API/UI | one `tracer-api` restart (a few seconds) |
| Edge worker | paused for ~3-5 min, then catches up (300 s window per run) |
| Health / CheckMK | may report WARNING while worker lag exceeds 240 s |

Schedule a **CheckMK downtime of ~20 minutes** for host `capsrv3`, service
`TRACER v2`, covering Phase C.

## Conventions

Run as root on capsrv3. Use the same shell for all steps:

```bash
R=/opt/tracer/TRACe-ExploRer-TRACER
M=/opt/tracer/py312-migration                  # tracer-writable working dir
as_tracer() { sudo -u tracer -H -- "$@"; }
```

Each phase ends with a check. Stop on any unexpected result.

## Phase A — preparation (no service impact)

### A1. Record current state

```bash
as_tracer mkdir -p "$M"
git -c safe.directory=$R -C $R rev-parse HEAD | tee "$M/before-sha"   # expect 7d4ef35...
git -c safe.directory=$R -C $R status --porcelain --untracked-files=no  # expect empty
python3 --version                                                       # Python 3.9.x
systemctl is-active tracer-api.service tracer-edge-worker.timer tracer-health-check.timer
curl -fsS http://127.0.0.1:8000/api/v2/health > "$M/health-before.json" && \
  python3 -c 'import json;d=json.load(open("'"$M"'/health-before.json"));print(d["status"],d["stale"])'
for v in backend-v2 topology-analyzer; do
  as_tracer $R/$v/.venv/bin/python --version
  as_tracer $R/$v/.venv/bin/python -m pip freeze --exclude-editable \
    | as_tracer tee "$M/$v-constraints.txt" >/dev/null
done
wc -l "$M"/*-constraints.txt
```

Proceed only if health is `ok` and all three units are `active`.

### A2. Install Python 3.12 (system packages)

```bash
dnf install -y python3.12 python3.12-pip
python3.12 --version                 # Python 3.12.x
python3 --version                    # MUST still be Python 3.9.x
readlink -f /usr/bin/python3         # MUST still be /usr/bin/python3.9
```

### A3. Build the new environments beside the old ones

```bash
for v in backend-v2 topology-analyzer; do
  test ! -e "$R/$v/.venv-py312" || { echo "$v/.venv-py312 already exists"; break; }
  as_tracer python3.12 -m venv "$R/$v/.venv-py312"
  as_tracer "$R/$v/.venv-py312/bin/python" -m pip install -U pip
done

as_tracer "$R/backend-v2/.venv-py312/bin/python" -m pip install \
  -c "$M/backend-v2-constraints.txt" -e "$R/backend-v2[test]"
as_tracer "$R/topology-analyzer/.venv-py312/bin/python" -m pip install \
  -c "$M/topology-analyzer-constraints.txt" -e "$R/topology-analyzer"
```

The constraints come from a 3.9 environment, so they include backports that
3.12 does not need (for example `exceptiongroup`). Those are simply not
installed; constraints never force an install.

### A4. Validate the new environments offline

```bash
for v in backend-v2 topology-analyzer; do
  echo "== $v"
  as_tracer "$R/$v/.venv-py312/bin/python" --version
  as_tracer "$R/$v/.venv-py312/bin/python" -m pip check
  # Expect only 3.9-only backports in the diff:
  diff <(as_tracer "$R/$v/.venv-py312/bin/python" -m pip freeze --exclude-editable) \
       "$M/$v-constraints.txt"
done
# Console scripts must point at the new environment's own interpreter:
head -1 "$R/backend-v2/.venv-py312/bin/uvicorn"                     # ...backend-v2/.venv-py312/bin/python
head -1 "$R/topology-analyzer/.venv-py312/bin/tracer-health-check"  # ...topology-analyzer/.venv-py312/bin/python
head -1 "$R/topology-analyzer/.venv-py312/bin/tracer-edge-worker"

as_tracer bash -c "cd $R/backend-v2 && .venv-py312/bin/python -m unittest discover -s tests" 2>&1 | tail -3
as_tracer bash -c "cd $R/topology-analyzer && .venv-py312/bin/python -m unittest discover -s tests" 2>&1 | tail -3
```

Both test suites must report `OK`.

Run the 3.12 health-check binary once, exactly as the service runs it, but
writing to a scratch file. It reads only the worker state, systemd, the API and
Elasticsearch:

```bash
systemd-run --wait --pipe --quiet \
  -p User=tracer -p Group=tracer \
  -p EnvironmentFile=/etc/tracer/edge-worker.env \
  -p WorkingDirectory=$R/topology-analyzer \
  $R/topology-analyzer/.venv-py312/bin/tracer-health-check \
    --state-file /var/lib/tracer/tracer-edge-worker.json \
    --output $M/health-py312-test.json >/dev/null; echo "exit=$?"
python3 -c 'import json;d=json.load(open("'"$M"'/health-py312-test.json"));print(d["status"],[c["name"]+":"+c["status"] for c in d["checks"]])'
```

Expect `exit=0` and every check `ok`.

### A5. Validate a candidate API on 127.0.0.1:8002

```bash
systemd-run --unit=tracer-api-py312-candidate \
  -p User=tracer -p Group=tracer \
  -p EnvironmentFile=/etc/tracer/api.env \
  -p WorkingDirectory=$R/backend-v2 \
  -p PrivateTmp=yes -p NoNewPrivileges=yes \
  $R/backend-v2/.venv-py312/bin/uvicorn tracer_api.main:app --host 127.0.0.1 --port 8002 --workers 1
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:8002/api/v2/status && break; sleep 1; done
ss -ltn 'sport = :8002'                # must be bound to 127.0.0.1 only

END=$(date -u -d '-15 min' +%Y-%m-%dT%H:%M:00Z); START=$(date -u -d "$END -1 hour" +%Y-%m-%dT%H:%M:00Z)
for q in "topology?start=$START&end=$END&coverage=90" \
         "topology/asn?start=$START&end=$END&coverage=90" \
         "topology?start=$START&end=$END&coverage=90&include_gaps=true"; do
  a=$(curl -fsS "http://127.0.0.1:8000/api/v2/$q" | python3 -c 'import json,sys;d=json.load(sys.stdin);d.pop("diagnostics",None);print(json.dumps(d,sort_keys=True))' | sha256sum)
  b=$(curl -fsS "http://127.0.0.1:8002/api/v2/$q" | python3 -c 'import json,sys;d=json.load(sys.stdin);d.pop("diagnostics",None);print(json.dumps(d,sort_keys=True))' | sha256sum)
  [ "$a" = "$b" ] && echo "IDENTICAL ${q%%\?*}" || echo "DIFFERENT ${q%%\?*}"
done

as_tracer $R/backend-v2/.venv-py312/bin/python -m tracer_api.drilldown_validation \
  --base-url http://127.0.0.1:8002 --start "$START" --end "$END" --coverage 90 --edge-rank 1 \
  --output $M/candidate-drilldown.json >/dev/null; echo "drilldown exit=$?"
as_tracer $R/backend-v2/.venv-py312/bin/python -m tracer_api.asn_validation \
  --base-url http://127.0.0.1:8002 --start "$START" --end "$END" --coverage 90 --edge-rank 1 \
  --output $M/candidate-asn.json >/dev/null; echo "asn exit=$?"

systemctl stop tracer-api-py312-candidate
ss -ltn 'sport = :8002' | grep -c LISTEN   # expect 0
```

Expect three `IDENTICAL` lines and validator exit status `0`. Phase A can run
days before Phase C; repeat A4/A5 if the deployed commit changes in between.

## Phase B — announce

- Schedule the ~20 minute CheckMK downtime (host `capsrv3`, service `TRACER v2`).
- Tell TRACER users that a brief API restart is expected.

## Phase C — cutover (maintenance window)

### C1. Pause the timers and wait for in-flight runs

```bash
systemctl stop tracer-edge-worker.timer tracer-health-check.timer
for u in tracer-edge-worker.service tracer-health-check.service; do
  while case "$(systemctl show -p ActiveState --value $u)" in activating|deactivating) true;; *) false;; esac; do sleep 2; done
done
systemctl show -p ActiveState --value tracer-edge-worker.service tracer-health-check.service   # inactive (or failed)
```

### C2. Switch both environments

```bash
cd "$R"
for v in backend-v2 topology-analyzer; do
  test -d "$v/.venv" -a ! -L "$v/.venv" && test -d "$v/.venv-py312" && test ! -e "$v/.venv-py39" \
    || { echo "unexpected layout in $v; stop"; break; }
  as_tracer mv -T "$v/.venv" "$v/.venv-py39"
  as_tracer ln -s .venv-py312 "$v/.venv"
done
ls -ld backend-v2/.venv* topology-analyzer/.venv*
backend-v2/.venv/bin/python --version          # Python 3.12.x
topology-analyzer/.venv/bin/python --version   # Python 3.12.x
```

### C3. Restart the API and run each oneshot once

```bash
systemctl restart tracer-api.service
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:8000/api/v2/status && break; sleep 1; done
readlink -f /proc/$(systemctl show -p MainPID --value tracer-api.service)/exe   # /usr/bin/python3.12

systemctl start tracer-edge-worker.service; echo "worker exit=$?"   # blocks until the run finishes
journalctl -u tracer-edge-worker.service -n 20 --no-pager
# Re-enable the timers BEFORE the health check: it checks that the worker timer is active.
systemctl start tracer-edge-worker.timer tracer-health-check.timer
systemctl is-active tracer-api.service tracer-edge-worker.timer tracer-health-check.timer
systemctl start tracer-health-check.service; echo "health-check exit=$?"   # expect 0
```

### C4. Validate

```bash
curl -fsS http://127.0.0.1:8000/api/v2/health | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["status"],d["stale"]);[print(" ",c["name"],c["status"]) for c in d["checks"]]'
/usr/lib/check_mk_agent/local/check_tracer      # expect: 0 "TRACER v2" ... TRACER healthy - ...
curl -s -o /dev/null -w 'public: %{http_code}\n' https://tracer.aglt2.org/
as_tracer $R/backend-v2/.venv/bin/python -m tracer_api.drilldown_validation \
  --base-url http://127.0.0.1:8000 --start now-1h --end now --coverage 90 --edge-rank 1 \
  --output $M/after-drilldown.json >/dev/null; echo "drilldown exit=$?"
as_tracer $R/backend-v2/.venv/bin/python -m tracer_api.asn_validation \
  --base-url http://127.0.0.1:8000 --start now-1h --end now --coverage 90 --edge-rank 1 \
  --output $M/after-asn.json >/dev/null; echo "asn exit=$?"
```

Health may show `worker_state` WARNING for a few minutes while the worker
catches up. Re-check after 10 minutes: health must be `ok` and the
`check_tracer` line must start with `0`. Then end the CheckMK downtime.

Watch for errors over the next hour:

```bash
journalctl -u tracer-api.service -u tracer-edge-worker.service -u tracer-health-check.service \
  --since -1h --no-pager -p warning
```

## Rollback (any time before cleanup)

```bash
systemctl stop tracer-edge-worker.timer tracer-health-check.timer
for u in tracer-edge-worker.service tracer-health-check.service; do
  while case "$(systemctl show -p ActiveState --value $u)" in activating|deactivating) true;; *) false;; esac; do sleep 2; done
done
cd "$R"
for v in backend-v2 topology-analyzer; do
  test -L "$v/.venv" -a -d "$v/.venv-py39" || { echo "unexpected layout in $v; stop"; break; }
  as_tracer rm "$v/.venv"                       # removes the symlink only: no trailing slash, no -r
  as_tracer mv -T "$v/.venv-py39" "$v/.venv"    # old scripts are valid again at their original path
done
systemctl restart tracer-api.service
readlink -f /proc/$(systemctl show -p MainPID --value tracer-api.service)/exe   # /usr/bin/python3.9
systemctl start tracer-edge-worker.service
systemctl start tracer-edge-worker.timer tracer-health-check.timer
systemctl start tracer-health-check.service; echo "health-check exit=$?"
/usr/lib/check_mk_agent/local/check_tracer
```

The `.venv-py312` environments can stay in place for another attempt.

## Cleanup (after at least 7 days without issues)

```bash
cd "$R"
for v in backend-v2 topology-analyzer; do
  test -L "$v/.venv" && readlink "$v/.venv" | grep -qx '.venv-py312' && as_tracer rm -rf -- "$v/.venv-py39"
done
as_tracer rm -rf -- "$M"
```

Keep the `python3.9` system package: it is the OS interpreter.

## Phase D — afterwards: deploy current master

Once Phase C is stable, `deploy-master.sh` works unchanged: its
`.venv/bin/python -m pip install -e ...` now runs Python 3.12 and satisfies
`requires-python >=3.12`. PR #162 can then be merged and deployed with the
normal validation in `deploy/capsrv3/DEVOPS.md` plus
`python -m tracer_api.corridor_validation`.

Note that `deploy-master.sh` does not pin dependencies, so the first master
deploy may upgrade libraries within the ranges in `pyproject.toml`. That is a
separate, normal deploy risk, not part of this migration.

## Repository follow-ups after a successful migration

- Done: `deploy/capsrv3/README.md` bootstrap uses `python3.12 -m venv` and the
  `.venv -> .venv-py312` symlink layout.
- Done: `CLAUDE.md` records Python 3.12 as the production interpreter.
- Pending: cleanup of `.venv-py39` and `/opt/tracer/py312-migration` after at
  least 7 days without issues (see Cleanup).
