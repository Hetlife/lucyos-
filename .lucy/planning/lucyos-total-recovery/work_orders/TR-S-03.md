# TR-S-03 — Machine and backup baseline

**Why:** The database is plain text on disk, and an unencrypted backup reports healthy (ISSUE-053).
**Current evidence:** `backup.create`, `health.check_backup`, `aion_core/host/`
**Executor:** CLAUDE_CODE + OWNER
**Scope:** `host` adapters: report disk encryption as yes/no/unknown (LUKS, FileVault), never guess; `health.py`: warn on unknown or missing disk encryption, unencrypted backup, group- or world-readable state; `backup.py`: 0600 archives and a `require_encryption` setting that refuses a plain backup; `docs/OPERATIONS.md`: owner checklist (disk encryption, screen lock, updates, two-step login on GitHub, Google, email and AI accounts, separate OS user)
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-01; live part needs Lucy-den

## Steps
1. Tests first, with fake adapter output.
2. Implement checks and the setting; default stays off until the owner has set a passphrase.
3. Owner or Codex runs `aion health` on Lucy-den and records the result.

## Acceptance tests
- an unencrypted latest backup is no longer reported as fully OK
- with the setting on and no passphrase, no archive is written
- live result recorded, including unknowns
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** turn the setting off; disk encryption itself is an owner step and may need a reinstall, so back up first
**Deliverables:** PR `task/TR-S-03-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
