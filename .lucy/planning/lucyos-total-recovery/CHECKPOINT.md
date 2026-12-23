# CHECKPOINT — 2026-09-30 15:19 UTC (20:49 IST)

Resume here. This file supersedes chat history. Anything marked (reported) is what an agent or the owner said, not something Fable observed.

## Baseline
- `origin/main` = `8125fb8` (#53 UI/UX research docs merged last). Contains #73 context compiler, #88, #89 whatsapp verb, #90 strict approvals, #91 planning package, #92 CI no-cancel.
- Tests: 841 OK on the router-fix branch before #53 (docs only since). CI run #400 on `d9ea25a` was still running at last look; its result and the run for `8125fb8` were not observed.
- Lucy-den pulled to `78d08dd` (observed via owner paste), then to `8125fb8` (reported by OpenClaw). `aion boot` healthy; Ollama has 11 local models; OpenClaw reachable on 127.0.0.1:18789.

## Done today
Total system review and 52 work orders; deterministic tools (`scripts/branch_ledger.py`, `scripts/planning_index.py`); OpenClaw `whatsapp` verb (TR-1-03); router now decides approvals only on the exact `APPROVE <ID>` / `DENY <ID>` form (ISSUE-035, was a live hazard); CI no longer cancels main; OpenClaw morning routine live (job `e87c8c68-22d2-4af7-8217-146374e85641`, 08:00 IST, now `whatsapp "status"` and `"blockers"`, reporter only) (reported).

## In flight, in order
1. **Merge branch `fable/openclaw-forwarding-rule`** (docs only): `lucy:` marker rule in the OpenClaw skill, corrected TR-1-05, TR-1-07, ISSUE-038/039, this file.
2. **Owner, Lucy-den:** `./aion task-update TASK-77EAD62D --status CANCELLED` (stray task made by forwarding the word "pulled"; not confirmed done).
3. **TR-1-05 live E2E** (`work_orders/TR-1-05.md`): probe approval, four `lucy:`-prefixed messages, audit export, masked evidence. The pass condition that matters: `lucy: don't approve A-<n>` decides nothing. Not started.
4. **Codex TR-0-04 census** (now also reads previous-boot logs for the desktop freeze, `fwupdmgr` pending firmware, clock) and **TR-0-06** archive tags.

## Next after the E2E
TR-0-03 re-freeze (drift is 6 files and will change again; freeze after the last protected merge) · TR-1-06 (needs `worker.py` override) · TR-1-07 · TR-1-02 · TR-2-02 backup push · TR-2-04 root defaults (needs override; ISSUE-036 confirmed on Lucy-den) · TR-C-01/02 cleanup · TR-4-02 executor registry · phase 5 projects. Critical path: `17_CRITICAL_PATH.md`.

## Open issues found today
ISSUE-036 root-default `AION_HOME` on a non-root host (masked because OpenClaw exports it) · ISSUE-037 stale resume pointer · ISSUE-038 forwarding ambiguity (docs fixed, code guard TR-1-07) · ISSUE-039 OpenClaw skill copy goes stale after each pull · desktop freeze and uninstalled `linux-firmware` on Lucy-den (unexamined; census collects evidence, no fix yet).

## Owner decisions still open
D-4 LucyNest authority · D-5 bridge restart policy · D-8 retire the Fable launch pack · D-11 delete tagged branches, PRs #2 and #62 (open at last check) · D-12 first workflow · D-13 tunnel · D-14 Mac timing. Also delete remote branch `fable/FABLE-10-override-20260930` (redundant).

## Do not redo
The system audit, branch ledger, capability matrix, harness audit and cleanup register are done (`00`..`17`). Re-run `python3 scripts/branch_ledger.py` for branch state instead of re-reading branches. The Meta direct bridge, SCG crypto gateway, LucyNest touch hardware and any new frontend are off the critical path.

## Rules that stayed in force
Fable authors protected-path changes; the owner merges them with admin bypass. OpenClaw runs only `lucyosctl` verbs, forwards only `lucy:`-prefixed messages, decides nothing. Agents never merge, never delete remote branches, never print secrets.

## Save the AION-side checkpoint (owner, Lucy-den, after merging and pulling)
This also clears the stale resume pointer (ISSUE-037):
```
./aion checkpoint --objective "Make LucyOS operable from the phone via OpenClaw, then executors, then projects" --current-state "main 8125fb8, healthy, OpenClaw whatsapp verb live" --next-action "Run TR-1-05 live E2E, then Codex census TR-0-04" --last-verified-success "Router fix, whatsapp verb and CI fix merged; boot healthy" --bottleneck "TR-1-05 live approval proof not yet run" --files-to-read ".lucy/planning/lucyos-total-recovery/CHECKPOINT.md"
```

## Update 2026-09-30 17:50 UTC
- `main` = `4a41b0b` (#93 forwarding rule merged). The `lucy:` rule is in the skill and in TR-1-05 on main.
- Lucy-den's `~/lucyos` is on local branch `feature/question-context-reduction` with no upstream (observed), so `git pull` is a no-op there (ISSUE-041). Whether it contains the router fix is unverified: run the TR-1-05 preflight.
- Stray task `TASK-77EAD62D` is CANCELLED (observed). Two probe approvals exist and are PENDING: A-108, A-109.
- New blocker found in that task's `last_error`: ISSUE-040, imported `/root/...` session log paths make every compile fail, so `aion work` cannot run tasks on Lucy-den. The E2E does not depend on it. TR-1-08 fixes it.
- TR-1-05 reordered: the old order could not detect the old bug. Loose message first, against a pending approval.

## Update 2026-09-30 19:57 UTC
- Owner preflight: `~/lucyos` is at `8125fb8` (equal to main, router fix present, `decision_hint` count 2) but **dirty with a coding agent's uncommitted work** in `cli.py`, `context.py`, `model_gateway.py`. The verb path lives in `cli.py`, so the E2E must not run from there. Decision: run it from a clean detached worktree `~/lucyos-main` (proved on a scratch copy: the loose message returns "Nothing was decided" and leaves the approval pending).
- `main` moved again to include #62. After the E2E passes, repoint OpenClaw's `LUCYOS_AION_BIN` (routine and forwarding) to `~/lucyos-main/aion` permanently.

## Update 2026-09-30 20:06 UTC (Lucy-den stuck; owner rebooting)
**TR-1-05 live E2E, first run (owner + OpenClaw, observed in the WhatsApp transcript):**
- Proven: exact `APPROVE A-109` decided through OpenClaw; `Approve A-108` (mixed case) decided, which is by design (`(?i)` pattern, pinned by a test); `don't approve A-108` returned "Nothing was decided", a reply only the fixed router emits, so the router fix is active on that path; `DENY A-108` after approval returned "already approved, nothing re-applied"; `why A-108` returned `Status: APPROVED` under two principals; `status` and `tasks` reach LucyOS.
- NOT yet proven: (1) a loose message leaving a PENDING approval pending (both probes were decided first); (2) attribution in the audit export (`decided_by` = `openclaw:<masked id>`). Close both with probe 3 and the one-block evidence command in `work_orders/TR-1-05.md` step 3b/4. Level 2 is not yet recorded as proven.
- The owner must not treat mixed-case acceptance as a finding; OpenClaw repeatedly reported it as one.

**Incident:** Lucy-den reported stuck; the owner is rebooting. This matches the earlier unexplained desktop freeze. After the reboot, capture previous-boot logs and confirm the journal is persistent (commands given in chat; result unknown). Do not install firmware before the logs are read.

**Resume order after the reboot:** `cd ~/lucyos-main && ./aion boot`, timers present (`systemctl --user list-timers | grep aion`), `./aion openclaw-check`; then probe 3 and the evidence block; then owner-run `./aion checkpoint ...` (command above, not yet confirmed run); then repoint OpenClaw's `LUCYOS_AION_BIN` to `~/lucyos-main/aion`.

**Still unmerged:** branch `fable/e2e-order-and-path-rebase` (docs only: corrected TR-1-05, TR-1-08, ISSUE-040/041, this update). Remote branch `fable/FABLE-10-override-20260930` is still to be deleted by the owner.

**Not done / unverified:** CI result for main after #62; whether `~/lucyos-main` exists yet; whether the stray-task cancel and the owner's dev-checkout edits survived the freeze (check `git -C ~/lucyos status`).

## Update 2026-10-01 02:00 IST (after the Lucy-den reboot)
- Observed: persistent journal present; `aion-work.timer` and `aion-maintenance.timer` active; OpenClaw reachable on 127.0.0.1:18789; `~/lucyos-main` exists and boots. Health shows required check `errors` failing (ISSUE-044) and authority drift 6.
- Freeze evidence read (ISSUE-042 update): no hang, OOM, watchdog, MCE or GPU-hang lines; ended in a clean shutdown; i915 GuC firmware 70.36.0 loaded vs 70.53.0 recommended. Leading hypothesis only.
- Next: owner runs `./aion errors`, updates `linux-firmware`, reboots, confirms the GuC version; then TR-1-05 probe 3 and the evidence block; then TR-1-08.
- Correction (same night): Ubuntu has no newer `linux-firmware`; the GuC line is advisory (driver initialised GuC/SLPC/RC fine). Fable over-weighted it. Plan is now: review and apply the 8 normal updates, enable SysRq, confirm SSH/Tailscale reachability for the next stall, and capture logs at the next freeze. Firmware is not hand-installed.

## Update 2026-10-04 (whole-program audit; Sonnet plan)
- `main` = `13f5e11` (#95 TR-1-08, #96 strategy-factory definitions, #97 CE-5-02 evidence sync). 864 tests OK; authority self still 6 drift; boundaries 2 warnings; only PR #2 open.
- Report: `18_AUDIT_20261004.md`. Operating plan for Sonnet (roles, waves, session loop, prompts): `19_SONNET_PLAN.md`. INDEX status column refreshed. New orders TR-2-06 (secrets escrow) and TR-C-05 (PR #2 salvage). New issues 045–048.
- PR #2 is not mergeable (no merge base; it is a 2026-09-05 snapshot). Decision: salvage and close via TR-C-05. Agent tag push was refused, so the owner runs the tag command in TR-C-05 before closing.
- Biggest unblocker: Fable F1, one override-batch PR to the baseline (ISSUE-047). Then the owner's Wave 0 on Lucy-den (probe 3, TR-1-08 live run, `./aion errors`, repoint `LUCYOS_AION_BIN`).

## Update 2026-10-04 (F1 override batch)
Branch `fable/F1-override-batch-20261004` adds `task_overrides` for TR-1-06, TR-2-04, TR-4-02, TR-4-05, TR-5-02, TR-5-03, TR-5-06, TR-5-07, TR-7-01, TR-C-01, TR-6-03, TR-C-03 (additions only, exact files). Deliberately not granted: TR-1-04 (waits for D-5), TR-4-05 beyond `db.py`/`worker.py`, TR-5-04 and TR-6-04 (need no protected file). A Sonnet session that needs another protected path stops with `BLOCKED_HIGH_MODEL_DECISION`. Re-freeze (TR-0-03, F2) still waits for the last protected merge: drift stays 6.

## Update 2026-11-07
Wave 1 and F1 merged; main 843 tests OK, boundaries 0, authority drift still 6. Next-phase plan: `20_NEXT_PHASE_PLAN.md` (prove → stabilize → governed loop → bounded autonomy → ship). Open PRs: #109, #111.

## Update 2026-11-14 (reality audit delta, Fable, cloud sandbox)
- Report: `21_REALITY_AUDIT_20261114.md`. Hosts were not reachable; every host fact above this line is still as old as its own date.
- Found and fixed on branch `fable/recovery-audit-20261114` (owner merges with admin bypass): ISSUE-049 main CI red since 11-07 (py3.9 runner), ISSUE-050 TR-* overrides unmatchable by the verifier.
- Verified: #115 + #111 + `task/fix-codex-worker-portable-20261102` + the fix merge cleanly, 897 tests OK. #109 is superseded by `a6b9fd4`.
- Next: `work_orders/TR-R-01.md`, then TR-0-03 re-freeze, TR-7-01, Stage A1–A3 on Lucy-den.

## Update 2026-11-14 (later)
- Owner merged #116, #117, #111, #115. `main` = `8e81cc2`: 897 tests OK, CI green on all required checks.
- Branch `fable/refreeze-and-mac-worker-20261114`: TR-7-01 (worker plist `StartInterval` 600) and TR-0-03 re-freeze, authority drift 7 -> 0. Owner merges with admin bypass (baseline is constitutional).
- Still open: close #109; owner-run branch deletion (77 CONTAINED, 8 PATCH_IN_BASE; agents cannot delete refs, ISSUE-046); Stage A1-A3 on Lucy-den; TR-5-01/5-02 projects.

## Update 2026-12-23 (sensitive data security added to the plan)
Owner asked for encrypted storage of sensitive information with layers, protocols, gates and a harness. Added `22_SENSITIVE_DATA_SECURITY.md`, TR-S-01..10, gate LS, D-18..D-21, ISSUE-051..053. Planning only; no code changed. Next: owner reviews, then TR-S-01.

## Update 2026-12-23 (owner workflows driven end to end)
- Merged: #121 (TR-S-02 worker part), #122 (ISSUE-054..058), #123 and #124 (TR-1-09, ISSUE-059..062). 927 tests, 3 skipped.
- All nine were found by running the real commands on a throwaway `AION_HOME`; the suite was green throughout. Do both before calling main healthy.
- Authority re-frozen after #124, drift 2 -> 0, under the same one-time owner exception.
- Known and open: the web Add box sends "[IDEA] ..." through the command router, so an idea containing "pause" pauses automation (iPhone interface work owns the fix).
- Lucy-den still has to be updated to get any of this. Next: TR-5-01, then TR-5-02, after the owner agrees.

## Update 2026-12-23 (companies and projects)
- TR-5-02 built under an owner exception (#127 permission, then the code PR): company and project records, scoping of context, memory and approvals, and limits enforced in the worker. Schema 12 -> 13; the upgrade is automatic.
- Next: re-freeze the authority hashes, TR-5-07 (secrets per company), ISSUE-065 (cloud cost), then TR-S-05/06 (vault).
