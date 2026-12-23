# TR-S-08 — Tamper-evident access record

**Why:** The live event rows can be edited before the chained export is made.
**Current evidence:** `reports.audit_export`, `reports.audit_verify`
**Executor:** CLAUDE_CODE
**Scope:** chain the stored vault events as they are written (additive columns in `db.py`), reuse the existing verify logic, copy the latest chain value daily to a place Lucy OS cannot rewrite; keep at least one year; `aion health` checks the chain
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-06

## Steps
1. Tests that edit, delete and reorder rows.
2. Write the chain in the same transaction as the event.
3. Choose the outside copy with the owner.

## Acceptance tests
- any edit, deletion or cut-off tail is reported, the tail by comparison with the outside copy
- refusals are recorded
- the record holds no content or client name
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** stop writing the chain; events remain
**Deliverables:** PR `task/TR-S-08-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
