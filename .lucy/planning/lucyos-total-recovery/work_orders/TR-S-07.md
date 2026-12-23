# TR-S-07 — Gate every open and every share

**Why:** Encryption alone does not decide who may see or send a file; approvals are not bound to an exact action (ISSUE-032).
**Current evidence:** `approvals.py`, `22_` section 6
**Executor:** CLAUDE_CODE
**Scope:** `aion vault open|share`; `approvals.py`: store and compare an action hash, single use, 24-hour expiry; reuse the existing approval queue; owner-present check for SECRET; `lock` overrides everything
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-06, TR-5-06

## Steps
1. Tests for reuse, expiry, edits and loose wording.
2. Bind approvals to the action hash for all approvals, not only the vault.
3. Add scope, purpose and role checks.

## Acceptance tests
- a changed file, destination or purpose voids the approval
- cross-company open refused and recorded
- text inside a document never changes a permission
- no chat command can open SECRET
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** flag off; approvals keep working for old rows
**Deliverables:** PR `task/TR-S-07-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
