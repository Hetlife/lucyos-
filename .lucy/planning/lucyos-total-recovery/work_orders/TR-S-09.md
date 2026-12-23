# TR-S-09 — Recovery, rotation and incident drills

**Why:** A vault that cannot be recovered, or locked quickly, is a risk of its own.
**Current evidence:** `22_` sections 5, 6 and 9
**Executor:** CODEX + OWNER
**Scope:** encrypted vault copy off the machine; key rotation that re-encrypts and verifies before removing old copies; runbook `docs/SECURITY_INCIDENTS.md` (lost device, leaked token, wrong recipient, ransomware) with who to call and the legal time limits
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-06, TR-S-08, TR-2-02, TR-2-03

## Steps
1. Restore on a second machine from backup plus offline key only.
2. Rotate one test company's key; interrupt it once on purpose.
3. Act out a lost laptop and time it.

## Acceptance tests
- restored items match the index hashes
- interrupted rotation leaves every item readable
- drill times and failures recorded in `evidence/`
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** old keys kept until the new copies are verified
**Deliverables:** PR `task/TR-S-09-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
