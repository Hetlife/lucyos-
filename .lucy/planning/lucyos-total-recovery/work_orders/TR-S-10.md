# TR-S-10 — Security harness, outside review and go-live

**Why:** The people and models that built it cannot be the only ones to say it is safe.
**Current evidence:** `22_` sections 7 and 8
**Executor:** CLAUDE_CODE + OWNER
**Scope:** complete the harness and make it a required check (workflow change by Fable, owner merge); owner engages an independent security reviewer; 14-day trial with one company and low-risk files
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-02 to TR-S-09

## Steps
1. Close gaps in the harness list.
2. Reviewer receives code and design, never real data; fix findings.
3. Owner records the go or no-go.

## Acceptance tests
- all six points of gate LS recorded in `evidence/`
- no serious review finding open
- trial shows 0 unexplained opens
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** `aion vault lock`, flag off; items stay recoverable with the recovery key
**Deliverables:** PR `task/TR-S-10-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
