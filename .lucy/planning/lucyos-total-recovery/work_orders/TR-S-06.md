# TR-S-06 — Build the vault store

**Why:** There is nowhere safe to keep sensitive documents.
**Current evidence:** `22_` sections 3 to 5
**Executor:** CLAUDE_CODE
**Scope:** `aion_core/vault.py`, additive `vault_items` table in `db.py`, `aion vault add|list|verify|lock`; opaque names; class and workspace required; encrypt to the scope key and the recovery key; atomic write; vault excluded from ordinary `aion export` and from `MEMORY`, search and context
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-02, TR-S-05, TR-5-02, TR-5-03

## Steps
1. Migration and upgrade test first.
2. Store and verify; no open or export command yet.
3. Harness cases for markers, permissions, symlinks and interruption.

## Acceptance tests
- marker string found nowhere outside the encrypted item
- tool or key missing: refuse, write nothing
- database, listing and file names reveal no label or client name
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** feature flag `vault_enabled` stays 0; additive table
**Deliverables:** PR `task/TR-S-06-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
