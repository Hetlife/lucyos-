# TR-S-01 — Ratify the sensitive data design and record overrides

**Why:** The vault touches protected files and adds a module; the authority baseline must allow that first.
**Current evidence:** `22_SENSITIVE_DATA_SECURITY.md`; decisions D-18 to D-21 in `11_`
**Executor:** FABLE + OWNER
**Scope:** ADR `.lucy/architecture/decisions/TR-S-sensitive-data.md`; baseline `task_overrides`: TR-S-02 (`worker.py`), TR-S-04 (`security.py`), TR-S-06 (`db.py`), TR-S-07 (`approvals.py`, `worker.py`), TR-S-08 (`db.py`); allowlist entry for one new module `aion_core/vault.py`
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** none

## Steps
1. Fable challenges the design and records what it changes.
2. Owner answers D-18 to D-21 or accepts the defaults.
3. Baseline PR; owner merges; re-freeze.

## Acceptance tests
- baseline lists exactly these overrides; ADR present; `verify_authority.py self` reports 0 drift
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** revert the baseline PR
**Deliverables:** PR `task/TR-S-01-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
