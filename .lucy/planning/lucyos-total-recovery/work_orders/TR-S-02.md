# TR-S-02 — Block sensitive tasks from outside AI services

**Why:** A CONFIDENTIAL or SECRET task is sent to the cloud worker today (ISSUE-051).
**Current evidence:** `worker._do_work` calls `run_cloud` without reading `data_class`; `model_gateway.DATA_POLICY` already refuses
**Executor:** CLAUDE_CODE
**Scope:** `aion_core/worker.py`: one outbound check used by `run_cloud`, the auxiliary gateway and every fallback. CONFIDENTIAL and SECRET never reach a non-local model; the task waits with a clear reason. Also cover commands in `exec_command` that call an AI tool, the task feed in `bridges/http_server.py` (CONFIDENTIAL is offered today, only SECRET is withheld), and compiled context that contains higher-class rows. Preview (`--dry-run`) shows the same answer
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-01

## Steps
1. Write failing tests: every class x model class x local model present/absent/failed.
2. Add the check at the last point before data leaves, plus at routing.
3. Record each refusal as an event without the content.

## Acceptance tests
- with a stub cloud command, 0 CONFIDENTIAL or SECRET prompts reach it in any combination
- PUBLIC and INTERNAL behave as before
- an unknown or empty class is refused
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** revert; no data change
**Deliverables:** PR `task/TR-S-02-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
