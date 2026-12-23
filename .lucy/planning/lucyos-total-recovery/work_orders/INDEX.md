# Work orders index

| ID | Title | Executor | Depends | Fable review | Status |
|---|---|---|---|---|---|
| [TR-0-01](TR-0-01.md) | Owner PR decisions and merges | OWNER | none | YES | PARTLY (only #2 left → TR-C-05) |
| [TR-0-02](TR-0-02.md) | Planning hygiene: one CURRENT plan, dangling refs fixed | DETERMINISTIC | none | NO | DONE |
| [TR-0-03](TR-0-03.md) | Authority re-freeze | FABLE | TR-0-01 (#73 merged) | YES | DONE 2026-11-14 (0 drift; redo after the next protected merge) |
| [TR-0-04](TR-0-04.md) | Runtime census on Lucy-den, Mark-2 and the LucyNest pad | CODEX | none | NO |  |
| [TR-0-05](TR-0-05.md) | PR #73 (context compiler) verification and override | FABLE | none | YES | DONE |
| [TR-0-06](TR-0-06.md) | Archive tags and branch-delete script | CODEX | none | NO |  |
| [TR-1-01](TR-1-01.md) | CI: never cancel in-progress runs on main | FABLE | none | YES | DONE (#92) |
| [TR-1-02](TR-1-02.md) | Boundary ratchet to zero warnings | CLAUDE_CODE | none | NO | PR open |
| [TR-1-03](TR-1-03.md) | Governed `whatsapp` verb on the OpenClaw bridge | CLAUDE_CODE | none | YES | DONE (#89) |
| [TR-1-04](TR-1-04.md) | Bridge service restart policy | CLAUDE_CODE | owner decision D-5; Fable adds `"TR-1-04": ["systemd/aion-br | NO |  |
| [TR-1-05](TR-1-05.md) | Live E2E: OpenClaw -> status and approve on Lucy-den | OPENCLAW + OWNER | TR-1-03 merged and pulled on Lucy-den | NO | PARTLY (probe 3 + export missing) |
| [TR-1-06](TR-1-06.md) | Decouple DET execution from the context compiler | CLAUDE_CODE | override `"TR-1-06": ["aion_core/worker.py"]` | YES | DONE (#115) |
| [TR-2-01](TR-2-01.md) | Clean-machine proof script | CLAUDE_CODE | none | NO |  |
| [TR-2-02](TR-2-02.md) | Configurable Drive remote and nightly encrypted backup push | CLAUDE_CODE | none | NO |  |
| [TR-2-03](TR-2-03.md) | Restore drill on Mark-2 from a Lucy-den archive | CODEX | TR-2-02 live | NO |  |
| [TR-2-04](TR-2-04.md) | Remove root and machine-specific defaults | CLAUDE_CODE | override `"TR-2-04": ["scripts/check_portability.py", "syste | NO |  |
| [TR-2-05](TR-2-05.md) | Cost per verified task metric | LOCAL_MODEL | none | NO |  |
| [TR-3-01](TR-3-01.md) | WhatsApp via OpenClaw live from the phone | OWNER + OPENCLAW | TR-1-03 merged; TR-1-05 done | NO |  |
| [TR-3-02](TR-3-02.md) | LucyNest authority decision | OWNER + FABLE | none | YES |  |
| [TR-3-03](TR-3-03.md) | Merge LucyNest source as inactive, tested code | CLAUDE_CODE | TR-3-02 (may merge before it as inactive source) | YES |  |
| [TR-3-04](TR-3-04.md) | Archive SCG/RPAB design docs; re-verify churn fix | CLAUDE_CODE | none | NO | PARTLY (docs PR open; churn fix needs worker.py override) |
| [TR-4-01](TR-4-01.md) | Install Ollama on the primary host | OWNER | none | NO | DONE (observed) |
| [TR-4-02](TR-4-02.md) | Executor registry and portable worker scripts | CLAUDE_CODE | overrides recorded; TR-0-04 census (which binaries exist) | YES |  |
| [TR-4-03](TR-4-03.md) | Context compiler live on one B task | CODEX | TR-0-05, TR-4-02 | NO |  |
| [TR-4-04](TR-4-04.md) | Routing report with cost per verified task per executor | DETERMINISTIC | TR-2-05, TR-4-02 | NO |  |
| [TR-4-05](TR-4-05.md) | Independent verification step for model outputs | CLAUDE_CODE | TR-4-02 (executor registry) preferred but not required | NO |  |
| [TR-4-06](TR-4-06.md) | Alternative-path memo for blocked tasks | CLAUDE_CODE | none | NO |  |
| [TR-5-01](TR-5-01.md) | Ratify the project/company/app schema and record overrides | FABLE + OWNER | TR-0-03 | YES | DONE for TR-5-02 (owner, 2026-12-23) |
| [TR-5-02](TR-5-02.md) | Companies and projects: records, scoping and limits | OPUS (owner exception) | override `"TR-5-02": [config.py, db.py, worker.py]` | YES | IN PROGRESS |
| [TR-5-03](TR-5-03.md) | Project scoping across tasks, memory, context, finance | CLAUDE_CODE | TR-5-02 | NO | covered by TR-5-02 |
| [TR-5-04](TR-5-04.md) | Integration manifest kind and lifecycle commands | CLAUDE_CODE | TR-5-02 | YES |  |
| [TR-5-05](TR-5-05.md) | SEVAA as the first integration manifest | CLAUDE_CODE | TR-5-04 | NO |  |
| [TR-5-06](TR-5-06.md) | Project policy enforced in routing, governor and worker | CLAUDE_CODE | TR-5-02, TR-5-01 | YES | worker part covered by TR-5-02 |
| [TR-5-07](TR-5-07.md) | Scoped secrets resolver | CLAUDE_CODE | TR-5-02 | YES |  |
| [TR-6-01](TR-6-01.md) | Mark-2 DC-1 deploy at the named SHA | CODEX | TR-0-03 wrote the SHA | YES |  |
| [TR-6-02](TR-6-02.md) | Clean-machine proof on a fresh Mark-2 user | CODEX | TR-2-01 | NO |  |
| [TR-6-03](TR-6-03.md) | Cherry-pick verify_installed_services.py | CLAUDE_CODE | none | NO | DONE (`a6b9fd4`; PR #109 superseded, close) |
| [TR-6-04](TR-6-04.md) | update.sh with verify and rollback | CLAUDE_CODE | TR-6-03 | YES |  |
| [TR-7-01](TR-7-01.md) | launchd aion-work periodic loop | CLAUDE_CODE | override | NO | DONE 2026-11-14 (Mac run still TR-7-02) |
| [TR-7-02](TR-7-02.md) | Execute the Mac runbook on the mini | OWNER + CODEX | phases 2, 4, 6; TR-7-01 | YES |  |
| [TR-7-03](TR-7-03.md) | Promote the Mac, demote Lucy-den, reboot test | CODEX + OWNER | TR-7-02 | YES |  |
| [TR-8-01](TR-8-01.md) | Set the SEVAA automation token | OWNER | none | NO |  |
| [TR-8-02](TR-8-02.md) | Nightly SEVAA reconcile and daily brief in maintenance | CLAUDE_CODE | TR-8-01 (live), TR-5-05 (manifest; optional) | NO |  |
| [TR-8-03](TR-8-03.md) | OpenClaw morning routine | OPENCLAW | TR-3-01 | NO | DONE (reported, routine live) |
| [TR-8-04](TR-8-04.md) | Second workload: strategy-factory project via the phase-5 path | OWNER + CLAUDE_CODE | TR-5-02..07, TR-4-02 | YES | PARTLY (#96 definitions) |
| [TR-C-01](TR-C-01.md) | Archive batch: stale work artefacts and decided proposals | DETERMINISTIC | override for deploy/queues | NO |  |
| [TR-C-02](TR-C-02.md) | Archive the four unreachable contract-skeleton modules | CLAUDE_CODE | none | NO | PR open |
| [TR-C-03](TR-C-03.md) | Consolidate skill-system design texts | CLAUDE_CODE | none | NO |  |
| [TR-C-04](TR-C-04.md) | Retire the Fable launch pack (after D-8) | CLAUDE_CODE | owner decision D-8 | YES |  |
| [TR-I-01](TR-I-01.md) | Control Center: task detail, agents view, project-scoped command | CLAUDE_CODE | none (project scoping waits for TR-5-03) | NO |  |
| [TR-I-02](TR-I-02.md) | Control Center: machines, routing, sessions, search | CLAUDE_CODE | TR-I-01 | NO |  |
| [TR-1-07](TR-1-07.md) | Guard: bridge messages that are not LucyOS commands must not become tasks | CLAUDE_CODE | TR-1-05 evidence | YES |  |
| [TR-1-08](TR-1-08.md) | Session logs with foreign absolute paths must not block task execution | CLAUDE_CODE | none | YES | DONE (#95, live run pending) |
| [TR-1-09](TR-1-09.md) | Approvals and holds end; automation restarts only on the exact word | OPUS (owner exception) | override `"TR-1-09": [router.py, worker.py]` | YES | DONE on merge |
| [TR-2-06](TR-2-06.md) | Encrypted secrets escrow backup (`aion secrets-backup`) | CLAUDE_CODE | none | YES | PR open |
| [TR-C-05](TR-C-05.md) | Resolve PR #2 by salvage and close (never merge) | CLAUDE_CODE + OWNER | none | NO | PR open (owner tag + close pending) |
| [TR-S-01](TR-S-01.md) | Ratify the sensitive data design and record overrides | FABLE + OWNER | none | YES | PROPOSED |
| [TR-S-02](TR-S-02.md) | Block sensitive tasks from outside AI services | CLAUDE_CODE | TR-S-01 (worker part taken early, owner exception) | YES | PARTLY (worker block in PR; AI tools run by `exec_command`, the HTTP task feed and copied context remain) |
| [TR-S-03](TR-S-03.md) | Machine and backup baseline | CLAUDE_CODE + OWNER | TR-S-01; live part needs Lucy-den | YES | PROPOSED |
| [TR-S-04](TR-S-04.md) | Detect Indian business and identity numbers | CLAUDE_CODE | TR-S-01 | YES | PROPOSED |
| [TR-S-05](TR-S-05.md) | Prove the encryption tool and key handling | CLAUDE_CODE + OWNER | TR-S-01, TR-S-03 | YES | PROPOSED |
| [TR-S-06](TR-S-06.md) | Build the vault store | CLAUDE_CODE | TR-S-02, TR-S-05, TR-5-02, TR-5-03 | YES | PROPOSED |
| [TR-S-07](TR-S-07.md) | Gate every open and every share | CLAUDE_CODE | TR-S-06, TR-5-06 | YES | PROPOSED |
| [TR-S-08](TR-S-08.md) | Tamper-evident access record | CLAUDE_CODE | TR-S-06 | YES | PROPOSED |
| [TR-S-09](TR-S-09.md) | Recovery, rotation and incident drills | CODEX + OWNER | TR-S-06, TR-S-08, TR-2-02, TR-2-03 | YES | PROPOSED |
| [TR-S-10](TR-S-10.md) | Security harness, outside review and go-live | CLAUDE_CODE + OWNER | TR-S-02 to TR-S-09 | YES | PROPOSED |

67 work orders. Status column refreshed 2026-10-04 (`18_AUDIT_20261004.md` §5); the roles and wave order are in `19_SONNET_PLAN.md`. Phases: 0 reality, 1 control plane, 2 runtime, 3 interfaces, 4 executors, 5 projects, 6 deployment, 7 Mac, 8 value, C cleanup, I interface, S sensitive data (`22_SENSITIVE_DATA_SECURITY.md`).
| [TR-R-01](TR-R-01.md) | Land the verified integration batch; main CI green | OWNER + FABLE | none | YES (#111) | DONE 2026-11-14 (#116, #117, #111, #115 merged; #109 still to close) |
