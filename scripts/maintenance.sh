#!/usr/bin/env bash
# Nightly maintenance: boot loop, backup with restore test, docs, health.
# Exits non-zero if health fails, so the timer surfaces a real problem.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export AION_HOME="${AION_HOME:-${HOME}/openclaw/shared_brain}"
AION="${REPO}/aion"

SESSION="$("${AION}" session start --actor openclaw --model-class DET \
           --objective "nightly maintenance")"
log() { "${AION}" session log "${SESSION}" --kind "$1" --text "$2" >/dev/null; }

# A step that fails must be named and must fail the run: a night without a
# backup is not "clean".  The remaining steps still run.
FAILED=""
step() {  # step <log kind> <what> <command...>
  local kind="$1" what="$2"; shift 2
  if "$@" >/dev/null; then
    log "$kind" "$what completed"
  else
    log failure "$what failed"
    FAILED="${FAILED:+${FAILED}, }${what}"
  fi
}

step action "boot loop"               "${AION}" boot
step action "notebook sync"           "${AION}" notebook sync
step action "backup and restore test" "${AION}" backup
step action "markdown surfaces"       "${AION}" sync-docs
step action "owner setup list"        "${AION}" owner-setup
step action "hands-off evaluation"    "${AION}" hands-off-evaluate
step test   "LearnRepo nightly"       "${AION}" learnrepo-run --mode nightly
step action "project evidence sync"   python3 "${REPO}/scripts/sync_project_evidence.py"
if "${AION}" scan "${REPO}" >/dev/null; then
  log test "secret scan clean"
else
  log failure "secret scan found credential-shaped content"
  FAILED="${FAILED:+${FAILED}, }secret scan"
fi

if "${AION}" health --deep >/dev/null; then
  log test "health check passed"
  if [ -n "${FAILED}" ]; then
    "${AION}" session end "${SESSION}" --outcome "maintenance steps failed: ${FAILED}" \
        --resume-point "re-run: scripts/maintenance.sh" >/dev/null
    echo "maintenance steps failed: ${FAILED}" >&2
    exit 1
  fi
  "${AION}" session end "${SESSION}" --outcome "nightly maintenance clean" \
      --resume-point "nothing pending" >/dev/null
  exit 0
fi

log failure "health check failed"
"${AION}" session end "${SESSION}" --outcome "health check failing" \
    --resume-point "run: aion health --deep" >/dev/null
"${AION}" health
exit 1
