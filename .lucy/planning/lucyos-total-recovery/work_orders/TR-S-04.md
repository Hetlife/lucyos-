# TR-S-04 — Detect Indian business and identity numbers

**Why:** PAN, GSTIN, Aadhaar and normal bank account numbers pass the scanner (ISSUE-052).
**Current evidence:** `security.scan_text`, probed 2026-12-23
**Executor:** CLAUDE_CODE
**Scope:** `aion_core/security.py`: patterns for PAN, GSTIN (checksum), Aadhaar (Verhoeff), IFSC, and account numbers only next to words such as account or A/C; report as `sensitive`, separate from `secret`, so existing refusals do not change
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-01

## Steps
1. Build invented positive samples and a negative set from existing docs and task text.
2. Add patterns and checksums.
3. Use findings to raise the class to CONFIDENTIAL and to block commits.

## Acceptance tests
- all invented samples found; no new findings in the current repository
- an ordinary task id, date, phone number or amount is not flagged
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** revert; detection only
**Deliverables:** PR `task/TR-S-04-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
