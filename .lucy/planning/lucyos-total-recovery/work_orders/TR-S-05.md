# TR-S-05 — Prove the encryption tool and key handling

**Why:** Vault crypto must be a reviewed tool, and losing keys loses the data.
**Current evidence:** `22_` section 5; `learnrepo` intake rules
**Executor:** CLAUDE_CODE + OWNER
**Scope:** LearnRepo review of `age` (source, licence, release verification, version pin); a trial wrapper outside the core; trials on Linux and macOS of TPM and Secure Enclave plugins and of the post-quantum recipient; a written owner procedure for making, storing and testing the recovery key; recommendation on moving backups from the in-house cipher to the same tool, keeping old archives readable
**Do not touch:** `.lucy/authority/**`, `scripts/verify_authority.py`, `.github/workflows/lucyos-ci.yml`, any protected path without a recorded override; no real sensitive data in tests, evidence or PRs
**Dependencies:** TR-S-01, TR-S-03

## Steps
1. Compare `age` with one AES-256 alternative using a table: review history, platforms, unattended use, recovery.
2. Run the trials with throwaway keys.
3. Owner rehearses recovery once with a dummy file.

## Acceptance tests
- a file made on Linux opens on macOS and the reverse
- a changed byte or wrong key gives an error and no output
- the recovery key alone opens every trial file
- keys never appear in arguments, logs or environment dumps
- full suite OK (count never drops), `./aion scan .`, `check_portability.py`, `verify_authority.py strict --base origin/main --branch <b>`, `anti-dup`, `check_boundaries.py` all exit 0; real exit codes in the report

**Security / rollback:** trial only; delete throwaway keys
**Deliverables:** PR `task/TR-S-05-<slug>`
**Stop conditions:** needs a protected file with no override → `BLOCKED_HIGH_MODEL_DECISION`
**Fable review required?** YES
