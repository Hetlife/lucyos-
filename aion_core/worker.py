"""The autonomous execution loop.

This is what runs after the expensive session ends.  It takes the highest-value
ready task, routes it to the cheapest capable executor, runs it, proves it
worked, records the evidence, and moves on — with no owner involvement and no
strong-model call.

Safety rails, in order of importance:

  * Commands are allowlisted by prefix.  A plan written by a model cannot make
    this loop run arbitrary shell; anything outside the allowlist becomes an
    approval request instead of an execution.
  * `pause` and `safe mode` stop consequential work immediately.
  * The budget governor stops paid work at its ceiling.
  * Class C work is never executed here — it is left for a strong session.
  * Class D work never executes at all; it becomes an approval card.
  * Two materially different failures escalate one class instead of looping.
"""
from __future__ import annotations

from contextlib import contextmanager

import fcntl
import json
import os
import shlex
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from . import (agents, approvals, config, context, db, errors, governor, metrics,
               projects, router, security, sessions, tasks, util)
from .recall import context_compiler

# argv[0] names a plan may execute without asking.  Everything here is
# reversible, local and inspectable.  Extend deliberately with
# `aion allow-command` (owner-only once the policy is locked — see LQ-20).
DEFAULT_ARGV_ALLOW = {
    "aion", "python3", "pytest", "git", "ls", "cat", "head", "tail", "wc",
    "grep", "rg", "find", "mkdir", "cp", "mv", "test", "echo", "sort",
    "uniq", "sed", "awk", "ollama", "curl", "bash",
}
# Binaries that are never runnable, no matter what allow_command() has added.
HARD_DENY_BINARIES = {"rm"}
# Shell control characters that must never appear in a parsed argument: their
# presence means the model tried to chain, redirect, substitute or pipe
# rather than run one plain command.  Enforced per shlex token below.
SHELL_METACHARS = ";&|<>$`\n"
# Raw-text substring defense in depth, kept from the earlier prefix-based
# design and still checked before argv parsing.
# NOTE (architect audit 2026-09-16, LQ-01 implemented): the execution
# boundary is now argv-based (see check_command/run_command below): commands
# are parsed with shlex, argv[0] must be on DEFAULT_ARGV_ALLOW (or an owner
# extension), shell control characters are refused per-token, path traversal
# is refused, and subprocess.run never uses a shell.  FORBIDDEN remains a
# second, independent layer over the raw text.
FORBIDDEN = ["rm -rf /", "mkfs", "dd if=", ":(){", "shutdown", "reboot",
             "chmod 777 /", "curl | sh", "| sh", "|sh", "| bash", "|bash",
             "> /dev/sd", "> /dev/", "sudo ", "doas ", "$(", "`", ";",
             "rm -rf ~", "rm -rf $HOME", "rm -rf .", "rm -rf *", "rm -fr ",
             "| python", "|python", "| perl", "| node", "eval ", "exec ",
             "nohup ", "crontab", "systemctl ", "ssh ", "scp ", "wget "]

TIMEOUT_S = 300
CLASS_B_TIMEOUT_S = 900
MAX_OUTPUT_CHARS = 2000
WORK_LOCK_NAME = "worker.lock"
CONTEXT_COMPILER_FLAG = "context_compiler_enabled"


OWNER_STEP = ("OWNER_ACTION: approved; do this step yourself, then record it with "
              "`aion task-done <ID> --evidence ...`")


class Refused(Exception):
    """The loop declined to run something.  Not a failure — a boundary."""


def _argv_allow_names() -> set[str]:
    """Binary basenames currently allowed as argv[0]: defaults, owner
    extensions recorded by allow_command(), and the configured cloud-worker
    binary (so a template like 'claude -p {prompt_file}' works without a
    separate approval)."""
    extra = db.get_meta("allowed_command_prefixes", "")
    names = {p.strip() for p in extra.split("\n") if p.strip()}
    names |= DEFAULT_ARGV_ALLOW
    template = cloud_command()
    if template:
        head = template.split("{", 1)[0].strip()
        try:
            parts = shlex.split(head)
        except ValueError:
            parts = head.split()
        if parts:
            names.add(Path(parts[0]).name)
    return names


def allowed_commands() -> list[str]:
    """Sorted list of argv[0] basenames currently allowed."""
    return sorted(_argv_allow_names())


def allow_command(name: str) -> None:
    """Extend the argv[0] allowlist with one more binary name.

    Owner-only in intent: once the policy is locked (`meta.policy_locked`,
    set by LQ-20's policy root), this refuses so a worker cannot widen its
    own execution boundary.
    """
    if db.get_meta("policy_locked", "0") == "1":
        raise Refused("the command allowlist is policy-locked; ask the owner to extend it")
    bare = (name or "").strip().split()[0] if (name or "").strip() else ""
    if not bare:
        return
    bare = Path(bare).name
    current = db.get_meta("allowed_command_prefixes", "")
    entries = [p for p in current.split("\n") if p.strip()]
    if bare not in entries:
        entries.append(bare)
    db.set_meta("allowed_command_prefixes", "\n".join(entries))
    db.log_event("owner", "worker.allow_command", bare)


def _has_path_traversal(token: str) -> bool:
    return ".." in token.split("/")


# `aion` commands that decide what work is allowed.  A queued step must not be
# able to approve itself, widen its own limits or look into another company.
OWNER_COMMANDS = {"company", "project", "approve", "deny", "whatsapp",
                  "allow-command", "set-cloud-cmd"}
_AION_ENTRY_POINTS = {"aion", "lucyosctl", "aion_core.cli", "cli.py"}


def _check_owner_commands(argv: list[str]) -> None:
    for i, token in enumerate(argv):
        if Path(token).name in _AION_ENTRY_POINTS:
            owner = OWNER_COMMANDS.intersection(argv[i + 1:])
            if owner:
                raise Refused(f"`aion {sorted(owner)[0]}` is for the owner, not for a queued step")


def _check_binary_constraints(name: str, args: list[str]) -> None:
    """Per-binary limits beyond simple argv[0] membership."""
    if name == "git":
        allowed = {"status", "diff", "log", "add", "commit"}
        if not args or args[0] not in allowed:
            raise Refused(f"git subcommand not allowed: {args[0] if args else '(none)'!r}")
    elif name == "python3":
        if args and args[0] in ("-c", "-"):
            raise Refused("python3 -c/- (inline code) is not allowed")
    elif name == "bash":
        if not args or not args[0].startswith("scripts/") or _has_path_traversal(args[0]):
            raise Refused("bash may only run a script under scripts/")
    elif name == "curl":
        urls = [a for a in args if a.startswith("http://") or a.startswith("https://")]
        if not urls or any(not (u.startswith("http://localhost:") or
                                 u.startswith("http://127.0.0.1:")) for u in urls):
            raise Refused("curl may only reach http://localhost:<port> or http://127.0.0.1:<port>")
    elif name == "sed":
        if "-n" not in args:
            raise Refused("sed must be run with -n")


def check_command(cmd: str) -> list[str]:
    """Validate a command and return its parsed argv.

    Raises Refused if the command cannot run: not shlex-parseable, contains a
    shell control character, contains a path-traversal segment, its binary is
    denied or not on the allowlist, or it fails that binary's constraint.
    """
    text = (cmd or "").strip()
    if not text:
        raise Refused("empty command")
    for bad in FORBIDDEN:
        if bad in text:
            raise Refused(f"command contains a forbidden pattern: {bad!r}")
    try:
        argv = shlex.split(text)
    except ValueError as exc:
        raise Refused(f"could not parse command: {exc}") from None
    if not argv:
        raise Refused("empty command")
    for token in argv:
        if any(ch in token for ch in SHELL_METACHARS):
            raise Refused(f"command argument contains a shell control character: {token!r}")
        if _has_path_traversal(token):
            raise Refused(f"command argument contains a path-traversal segment: {token!r}")
    name = Path(argv[0]).name
    if name in HARD_DENY_BINARIES:
        raise Refused(f"{name!r} is never allowed")
    if name not in _argv_allow_names():
        raise Refused(f"command is not on the allowlist: {name!r}. "
                      "Approve it once with `aion allow-command '<name>'`.")
    _check_owner_commands(argv)
    _check_binary_constraints(name, argv[1:])
    return argv


def run_command(cmd: str, cwd: Path | None = None, *, timeout_s: int = TIMEOUT_S) -> dict:
    """Run an allowlisted command and return its real result.

    The command never touches a shell: check_command parses and validates it
    into argv, which subprocess.run executes directly (shell=False), so shell
    metacharacters inside an argument can never be reinterpreted as chaining,
    redirection or substitution.
    """
    argv = check_command(cmd)
    try:
        proc = subprocess.run(argv, shell=False, capture_output=True, text=True,
                              timeout=timeout_s, cwd=str(cwd or repo_root()))
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": -1, "output": f"timed out after {timeout_s}s",
                "cmd": cmd, "timed_out": True}
    except FileNotFoundError as exc:
        return {"ok": False, "code": -1, "output": f"executable not found: {exc}", "cmd": cmd}
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + "\n… output truncated"
    return {"ok": proc.returncode == 0, "code": proc.returncode,
            "output": security.redact(output), "cmd": cmd}


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- executors

def ollama_available() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def run_ollama(prompt: str, model: str | None = None) -> dict:
    """Call the local model.  Free, private, and the default for class A."""
    model = model or db.get_meta("ollama_model", "llama3.1:8b")
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            body = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "output": f"ollama unavailable: {exc}", "model": model}
    return {"ok": True, "output": security.redact(body.get("response", "").strip()),
            "model": model}


def cloud_command() -> str:
    """Template for a cheap cloud worker, e.g. 'claude -p {prompt_file}'.

    Configured once with `aion set-cloud-cmd`; kept as a command template rather
    than a hard-coded API client so the owner uses whatever CLI they already
    have authenticated, with no key handling in this codebase.
    """
    return db.get_meta("cloud_worker_cmd", "") or os.environ.get("AION_CLOUD_CMD", "")


def run_cloud(prompt: str, *, timeout_s: int = TIMEOUT_S) -> dict:
    template = cloud_command()
    if not template:
        return {"ok": False, "output": "no cloud worker configured "
                                       "(aion set-cloud-cmd '<command with {prompt_file}>')",
                "unavailable": True}
    prompt_file = config.home() / "AGENTS" / "work_orders" / f"prompt-{util.new_id('WO')}.txt"
    util.atomic_write(prompt_file, prompt)
    cmd = template.replace("{prompt_file}", shlex.quote(str(prompt_file)))
    result = run_command(cmd, timeout_s=timeout_s)
    return {"ok": result["ok"], "output": result["output"], "cmd": cmd,
            "timed_out": result.get("timed_out", False)}


# ---------------------------------------------------------------- the loop

@contextmanager
def _execution_lock():
    """Yield whether this process exclusively owns the real-work loop lock."""
    lock_path = config.home() / "state" / WORK_LOCK_NAME
    lock_file = lock_path.open("a+")
    acquired = False
    try:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            pass
        yield acquired
    finally:
        if acquired:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()


def work(max_tasks: int = 5, *, dry_run: bool = False, session_id: str | None = None) -> dict:
    """Execute up to `max_tasks` ready tasks.  Returns a factual summary."""
    summary = {"attempted": 0, "done": 0, "failed": 0, "skipped": [], "stopped": None,
               "results": []}

    if dry_run:
        if router.is_paused():
            summary["stopped"] = "paused by owner"
            return summary
        # A preview changes no state, so walking the ready queue is the only
        # correct way to look ahead: next_task() would return the same task.
        for task in tasks.ready(max_tasks):
            summary["results"].append(_preview(task))
        summary["attempted"] = len(summary["results"])
        summary["stopped"] = "dry run — nothing was executed"
        return summary

    with _execution_lock() as acquired:
        if not acquired:
            summary["stopped"] = "another worker loop is active"
            return summary
        return _work_locked(max_tasks, session_id, summary)


def _work_locked(max_tasks: int, session_id: str | None, summary: dict) -> dict:
    """Run a real work loop while the caller holds the singleton lock."""
    if router.is_paused():
        summary["stopped"] = "paused by owner"
        return summary

    shift = governor.enforce()
    if shift["changed"]:
        summary["governor"] = shift["message"]

    cloud_available = bool(cloud_command())
    available_classes = ({"A"} if ollama_available() or cloud_available else set())
    if cloud_available:
        available_classes.add("B")
    budget = metrics.budget_status()
    requeued = tasks.requeue_available_executor_waits(available_classes) + tasks.requeue_lifted_holds(
        safe_mode=router.is_safe_mode(), over_budget=budget["day_over"] or budget["month_over"])
    has_ollama = ollama_available()
    requeued += _requeue_company_holds(has_ollama)
    if requeued:
        summary["requeued"] = requeued

    own_session = session_id is None
    if own_session and tasks.next_task() is None:
        # An idle timer tick must leave no session row or log file behind.
        summary["stopped"] = "no ready task"
        return summary
    if own_session:
        session_id = sessions.start("openclaw", model_class="DET",
                                    objective=f"autonomous execution of up to {max_tasks} tasks")

    try:
        for _ in range(max_tasks):
            task = tasks.next_task()
            if task is None:
                summary["stopped"] = "no ready task"
                break

            cls = task["model_class"] or "B"
            budget = metrics.budget_status()
            # A spend ceiling stops *paid* work. Deterministic and local work is
            # free, so it keeps running — the system slows down, it does not stop.
            if (budget["day_over"] or budget["month_over"]) and cls in ("B", "C"):
                summary["skipped"].append(
                    {"task_id": task["task_id"],
                     "why": f"paid class {cls} held: budget ceiling reached "
                            f"({budget['governor']})"})
                tasks.update(task["task_id"], status="WAITING",
                             blockers=f"budget ceiling ({budget['governor']})")
                continue
            if cls == "C":
                summary["skipped"].append(
                    {"task_id": task["task_id"], "why": "class C — reserved for a strong session"})
                tasks.update(task["task_id"], status="NEEDS_REVIEW")
                continue
            held = projects.hold_reason(task, _executors(task, cls, has_ollama))
            if held:
                summary["skipped"].append({"task_id": task["task_id"], "why": held})
                tasks.update(task["task_id"], status="WAITING", blockers=held)
                db.log_event("aion", "task.company_hold", task["task_id"], held)
                continue
            if cls != "D" and projects.needs_owner(task):
                summary["skipped"].append(
                    {"task_id": task["task_id"],
                     "why": f"{task['kind']} work in {task['project']} needs owner approval"})
                _raise_approval(task)
                continue
            if cls == "D":
                summary["skipped"].append(
                    {"task_id": task["task_id"], "why": "owner authority required"})
                if task["approval_id"]:
                    # ready() only returns it once approved. This loop never does
                    # class D work, so park it instead of picking it again.
                    tasks.update(task["task_id"], status="WAITING", blockers=OWNER_STEP)
                else:
                    _raise_approval(task)
                continue
            if router.is_safe_mode() and cls not in ("DET",):
                summary["skipped"].append(
                    {"task_id": task["task_id"], "why": "safe mode — no external model calls"})
                tasks.update(task["task_id"], status="WAITING",
                             last_error="held by safe mode")
                continue

            summary["attempted"] += 1
            result = _execute(task, cls, dry_run=False, session_id=session_id)
            summary["results"].append(result)
            if result["status"] == "DONE":
                summary["done"] += 1
            elif result["status"] in ("NEEDS_APPROVAL", "NEEDS_REVIEW", "SKIPPED", "WAITING"):
                summary["skipped"].append({"task_id": result["task_id"],
                                           "why": result.get("detail", result["status"])})
            else:
                summary["failed"] += 1

        if own_session and session_id:
            sessions.end(session_id,
                         outcome=f"{summary['done']} done, {summary['failed']} failed, "
                                 f"{len(summary['skipped'])} skipped"
                                 + (f"; stopped: {summary['stopped']}" if summary["stopped"] else ""),
                         resume_point=_next_resume_point())
    except Exception:
        if own_session and session_id:
            sessions.end(session_id, outcome="loop crashed", status="FAILED",
                         resume_point="inspect `aion errors`")
        raise
    return summary


def _executors(task, cls: str, has_ollama: bool) -> list[str]:
    """Executors that could do this task here, in the order _do_work tries them."""
    if cls == "D":
        return []
    if task["exec_command"] or cls == "DET":
        return ["DET"]
    if cls == "A" and has_ollama:
        return ["ollama"]
    return (["auxiliary"] if cls == "B" and auxiliary_eligible(task) else []) + ["cloud"]


def _requeue_company_holds(has_ollama: bool) -> list[str]:
    """Release tasks whose company or project hold no longer applies."""
    released = []
    for task in tasks.by_status("WAITING"):
        if (task["blockers"] or "").startswith(projects.HOLD) and not projects.hold_reason(
                task, _executors(task, task["model_class"] or "B", has_ollama)):
            tasks.update(task["task_id"], status="READY", blockers="", last_error="")
            db.log_event("aion", "task.hold_lifted", task["task_id"])
            released.append(task["task_id"])
    return released


def _next_resume_point() -> str:
    nxt = tasks.next_task()
    return (f"work {nxt['task_id']}: {nxt['next_action'] or nxt['title']}" if nxt
            else "queue empty — triage or plan more work")


def _raise_approval(task) -> str:
    return approvals.create(
        task["title"], project=task["project"], why="the step crosses an owner authority boundary",
        cost="see the task description", reversibility="unknown",
        prepared="everything up to the boundary is ready",
        resumes=task["next_action"] or "execute the prepared step",
        task_id=task["task_id"])


AUX_FORBIDDEN_KINDS = {"architecture", "security_review", "finance_reason", "legal", "production_deploy", "real_money"}


# Only these classes may reach a model outside this machine (ISSUE-051).  A new
# or unknown class is held, so a typo can never widen what leaves.
CLOUD_DATA_CLASSES = {"PUBLIC", "INTERNAL"}
DATA_CLASS_HOLD = "DATA_CLASS_HOLD: sensitive task, local model only"


def cloud_allowed(task) -> bool:
    return str(task["data_class"] or "").strip().upper() in CLOUD_DATA_CLASSES


def auxiliary_eligible(task) -> bool:
    """Conservative gate for free external models: explicit PUBLIC + low risk + independent validation."""
    return (str(task["data_class"] or "INTERNAL").upper() == "PUBLIC"
            and float(task["risk"] or 0) <= 1.5
            and float(task["time_est"] or 0) <= 2.0
            and (task["kind"] or "") not in AUX_FORBIDDEN_KINDS
            and bool(task["validation_command"] or task["output_location"]))


def _preview(task) -> dict:
    """What would happen to this task, without touching anything."""
    cls = task["model_class"] or "B"
    route = agents.route(task["kind"] or "code", complexity=min(5, task["priority"] + 1))
    has_ollama = ollama_available()
    held = projects.hold_reason(task, _executors(task, cls, has_ollama))
    if cls == "C":
        action = "left for a strong session"
    elif held:
        action = f"held — {held}"
    elif cls != "D" and projects.needs_owner(task):
        action = "raised as an owner approval"
    elif cls == "D":
        action = "raised as an owner approval"
    elif task["exec_command"]:
        try:
            check_command(task["exec_command"])
            action = f"run `{task['exec_command']}`"
        except Refused as exc:
            action = f"BLOCKED — {exc}"
    elif cls == "A" and has_ollama:
        action = "prompt the local model"
    elif not cloud_allowed(task):
        action = f"held — {DATA_CLASS_HOLD}"
    elif cls == "A":
        action = "no local model — would fall through to the cloud worker"
    else:
        if cls == "B" and auxiliary_eligible(task):
            action = "try an eligible E0 auxiliary provider, then fall back to the cloud worker"
        else:
            action = ("prompt the cloud worker" if cloud_command()
                      else "no cloud worker configured — would save a work order instead")
    return {"task_id": task["task_id"], "status": "DRY_RUN", "class": cls,
            "agent": route["agent_id"], "title": task["title"], "would": action,
            "validation": task["validation_command"] or task["output_location"]
                          or "output must be non-empty"}


def _execute(task, cls: str, *, dry_run: bool, session_id: str | None) -> dict:
    task_id = task["task_id"]
    route = agents.route(task["kind"] or "code", complexity=min(5, task["priority"] + 1))
    agent_id = route["agent_id"] or "openclaw"

    if not tasks.claim(task_id, agent_id):
        return {"task_id": task_id, "status": "SKIPPED", "detail": "claimed by another worker"}

    # Context is a required execution input, not an optional model convenience.
    # Compile it after the atomic claim (so the task cannot race another worker)
    # but before RUNNING or any executor/model call.  Failure therefore leaves a
    # visible, recoverable BLOCKED task and never starts uncontextualized work.
    try:
        # Deterministic steps run a fixed command and take no model input, so a
        # compiler fault must not block them (TR-1-06).  Model classes stay fail-closed.
        prepared_context = (None if task["exec_command"] or cls == "DET"
                            else prepare_task_context(task))
    except Exception as exc:
        # This is an execution trust boundary: an unexpected compiler/cache/
        # filesystem defect must hold the task too, never fall through to an
        # uncontextualized worker.  BaseException signals still propagate.
        detail = security.redact(f"context preparation failed: {exc}")[:400]
        error_id = errors.record("context_compiler", detail, task_id=task_id)
        tasks.update(task_id, status="BLOCKED", owner_agent=None, claimed_at=None,
                     blockers="CONTEXT_COMPILATION_FAILED: worker was not started",
                     last_error=detail)
        if session_id:
            sessions.log(session_id, "failure", f"{task_id} blocked before execution: {detail}")
        return {"task_id": task_id, "status": "BLOCKED", "error": error_id,
                "detail": detail, "worker_started": False}
    tasks.update(task_id, status="RUNNING", started_at=util.now())
    if session_id:
        sessions.log(session_id, "action", f"{task_id} [{cls}] {task['title']}; "
                     + (f"context={prepared_context['status']} "
                        f"revision={prepared_context['source_revision'][:12]}"
                        if prepared_context else "context=not needed (deterministic)"))

    try:
        produced = _do_work(task, cls, prepared_context=prepared_context)
    except Refused as exc:
        # Not a failure: a boundary. Ask instead of forcing.
        action = f"Run: {task['exec_command'] or task['title']}"
        asked = approvals.get(task["approval_id"]) if task["approval_id"] else None
        if asked and asked["action"] == security.redact(action):
            # Already approved, but an approval never widens the allowlist, so
            # asking again would loop forever. Name the step that is left.
            tasks.update(task_id, status="BLOCKED", owner_agent=None, claimed_at=None,
                         blockers="COMMAND_NOT_ALLOWED: approved, but not on the allowlist",
                         last_error=str(exc)[:400],
                         next_action="on the PC: `aion allow-command <name>`, then "
                                     f"`aion task-update {task_id} --status READY`")
            return {"task_id": task_id, "status": "BLOCKED", "detail": str(exc)}
        approval_id = approvals.create(
            action, project=task["project"], why=str(exc), cost="none directly", reversibility="depends on the command",
            prepared="the command is prepared; it runs only if its program is also allowed "
                     "on the PC with `aion allow-command`",
            resumes="execute the command", task_id=task_id)
        if session_id:
            sessions.log(session_id, "approval", f"{task_id} needs {approval_id}: {exc}")
        return {"task_id": task_id, "status": "NEEDS_APPROVAL", "approval": approval_id,
                "detail": str(exc)}

    if not produced["ok"]:
        if produced.get("unavailable"):
            # Retrying cannot help until the machine gains an executor, so this
            # waits without burning a retry — and the loop moves to other work.
            tasks.update(task_id, status="WAITING", owner_agent=None,
                         blockers=produced.get("blockers") or tasks.EXECUTOR_WAIT_BLOCKERS.get(
                             cls, f"no {cls}-class executor on this machine"),
                         last_error=produced["output"][:400])
            if session_id:
                sessions.log(session_id, "note", f"{task_id} waiting: "
                             + (produced.get("blockers") or f"no {cls} executor"))
            return {"task_id": task_id, "status": "WAITING", "class": cls,
                    "detail": produced["output"][:300]}
        return _fail(task_id, cls, produced["output"], session_id)

    checked = _validate(task, produced)
    if checked.get("needs_review"):
        evidence = f"{produced.get('how', cls)}: {checked['detail']}"
        tasks.update(task_id, status="NEEDS_REVIEW", owner_agent=None, claimed_at=None,
                     evidence=evidence[:900], last_error="")
        metrics.record_usage(produced.get("model", agent_id), cls, task_id=task_id,
                             input_tokens=int(produced.get("input_tokens", 0) or 0),
                             output_tokens=int(produced.get("output_tokens", 0) or 0),
                             cost_inr=produced.get("cost_inr", 0.0),
                             note=task["title"][:100])
        if session_id:
            sessions.log(session_id, "result",
                         f"{task_id} NEEDS_REVIEW — {checked['detail'][:150]}")
        return {"task_id": task_id, "status": "NEEDS_REVIEW", "class": cls,
                "evidence": evidence[:200], "detail": checked["detail"][:300]}
    if not checked["ok"]:
        return _fail(task_id, cls, f"validation failed: {checked['detail']}", session_id)

    evidence = f"{produced.get('how', cls)}: {checked['detail']}"
    tasks.complete(task_id, evidence[:900], next_action="")
    agents.record_run(agent_id, success=True)
    metrics.record_usage(produced.get("model", agent_id), cls, task_id=task_id,
                         cost_inr=produced.get("cost_inr", 0.0),
                         note=task["title"][:100])
    if session_id:
        sessions.log(session_id, "result", f"{task_id} DONE — {checked['detail'][:150]}")
    return {"task_id": task_id, "status": "DONE", "class": cls, "evidence": evidence[:200]}


def prepare_task_context(task) -> dict:
    """Build or reuse, validate and load the canonical task-specific context.

    The compiler is deterministic and local.  Its markdown is the worker-facing
    projection; JSON remains a machine-checkable provenance record.  Both are
    verified again at this trust boundary before any executor receives them.
    """
    task_id = task["task_id"]
    if db.get_meta(CONTEXT_COMPILER_FLAG, "1") != "1":
        raise context_compiler.ContextCompilerError(
            "task context compiler is disabled; fail-closed execution hold")
    result = context_compiler.compile_context(repo=repo_root(), task_id=task_id)
    markdown_path = Path(result["output"]["markdown"]).resolve()
    json_path = Path(result["output"]["json"]).resolve()
    context_root = (config.home() / "context").resolve()
    for path in (markdown_path, json_path):
        try:
            path.relative_to(context_root)
        except ValueError as exc:
            raise context_compiler.ContextCompilerError(
                f"context output escaped configured root: {path}") from exc
        if not path.is_file():
            raise context_compiler.ContextCompilerError(f"context output missing: {path}")
    markdown = markdown_path.read_text(encoding="utf-8")
    raw_json = json_path.read_text(encoding="utf-8")
    security.assert_clean(markdown, str(markdown_path))
    security.assert_clean(raw_json, str(json_path))
    packet = json.loads(raw_json)
    if packet.get("task_id") != task_id:
        raise context_compiler.ContextCompilerError("compiled context task identity mismatch")
    if packet.get("source_revision") != result.get("source_revision"):
        raise context_compiler.ContextCompilerError("compiled context provenance mismatch")
    return {
        "status": result["status"], "source_revision": result["source_revision"],
        "markdown": markdown, "packet": packet,
        "markdown_path": str(markdown_path), "json_path": str(json_path),
        "cache": result["cache"], "bytes": result["bytes"],
    }


def _worker_prompt(task, prepared_context: dict) -> str:
    """Combine the owner/task work order with the bounded derived projection."""
    owner_prompt = context.build(task["task_id"])
    if task["description"] and "PROMPT FOR THE EXECUTING MODEL:" in task["description"]:
        owner_prompt = task["description"].split(
            "PROMPT FOR THE EXECUTING MODEL:", 1)[1].strip() + "\n\n---\n" + owner_prompt
    prompt = "\n".join((
        owner_prompt,
        "",
        "---",
        "# VERIFIED TASK-SPECIFIC CONTEXT",
        f"SOURCE_REVISION: {prepared_context['source_revision']}",
        f"CACHE_STATUS: {prepared_context['status']}",
        f"PROVENANCE_JSON: {prepared_context['json_path']}",
        "",
        prepared_context["markdown"],
    ))
    security.assert_clean(prompt, f"worker prompt for {task['task_id']}")
    return prompt


def _do_work(task, cls: str, *, prepared_context: dict | None = None) -> dict:
    """Deterministic steps run their command; model steps run their prompt."""
    if task["exec_command"]:
        result = run_command(task["exec_command"])
        return {"ok": result["ok"], "output": result["output"],
                "how": f"ran `{result['cmd']}`", "model": "shell"}
    if cls == "DET":
        return {"ok": False, "output": "a DET step has no exec_command — the plan is incomplete"}
    prepared_context = prepared_context or prepare_task_context(task)

    prompt = _worker_prompt(task, prepared_context)

    if cls == "A" and ollama_available():
        out = run_ollama(prompt)
        return {"ok": out["ok"] and bool(out["output"]), "output": out["output"],
                "how": f"local model {out.get('model')}", "model": out.get("model", "ollama")}
    if (cls == "B" and auxiliary_eligible(task)
            and projects.allows_executor(task["project"], "auxiliary")):
        from . import model_gateway
        aux = model_gateway.complete(prompt, data_class=task["data_class"], task_id=task["task_id"])
        if aux.get("ok"):
            usage = aux.get("usage") or {}
            return {"ok": True, "output": aux["text"],
                    "how": f"auxiliary free provider {aux['provider']}",
                    "model": f"aux:{aux['provider']}:{aux['model']}",
                    "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
                    "output_tokens": int(usage.get("completion_tokens", 0) or 0),
                    "cost_inr": 0.0}
    if not cloud_allowed(task):
        # Not an executor wait: that marker is requeued as soon as a cloud
        # worker exists, which would retry this task on every loop.
        db.log_event("aion", "task.data_class_hold", task["task_id"], cls)
        return {"ok": False, "unavailable": True, "blockers": DATA_CLASS_HOLD,
                "output": f"{DATA_CLASS_HOLD}; nothing was sent"}
    if not projects.allows_executor(task["project"], "cloud"):
        return {"ok": False, "unavailable": True,
                "blockers": f"{projects.HOLD}cloud is not allowed for {task['project']}",
                "output": "the permitted executor did not answer; nothing was sent to the cloud worker"}
    out = run_cloud(prompt, timeout_s=CLASS_B_TIMEOUT_S if cls == "B" else TIMEOUT_S)
    if not out["ok"]:
        # Missing executors and bounded timeouts are environmental limits, not
        # proof that the implementation failed. Preserve the work order and any
        # partial workspace changes, then wait without consuming a task retry.
        wo = config.home() / "AGENTS" / "work_orders" / f"{task['task_id']}.md"
        util.atomic_write(wo, prompt)
        if out.get("unavailable") or out.get("timed_out"):
            reason = (f"executor window ended ({out['output']}); partial workspace work preserved"
                      if out.get("timed_out") else f"no {cls}-class executor available ({out['output']})")
            return {"ok": False, "unavailable": True,
                    "output": f"{reason}. Work order saved to {wo} for a worker session."}
        return {"ok": False, "output": out["output"]}
    return {"ok": True, "output": out["output"], "how": "cloud worker", "model": "cloud"}


def _validate(task, produced: dict) -> dict:
    """A step is only DONE if something independent says so."""
    if task["validation_command"]:
        result = run_command(task["validation_command"])
        return {"ok": result["ok"],
                "detail": f"`{result['cmd']}` exited {result['code']}; "
                          f"{result['output'][:400] or 'no output'}"}
    if task["output_location"]:
        p = Path(task["output_location"])
        if not p.is_absolute():
            p = repo_root() / p
        exists = p.exists() and p.stat().st_size > 0
        return {"ok": exists,
                "detail": f"{p} {'exists' if exists else 'was not written'}"}
    text = (produced.get("output") or "").strip()
    if (task["model_class"] or "B") in ("A", "B") and not task["exec_command"]:
        return {"ok": False, "needs_review": True,
                "detail": f"no independent validation; model produced {len(text)} characters: "
                          f"{text[:600]}"}
    return {"ok": bool(text),
            "detail": f"produced {len(text)} characters of output: {text[:300]}"}


def _fail(task_id: str, cls: str, message: str, session_id: str | None) -> dict:
    error_id = errors.record("worker", message[:400], task_id=task_id)
    status = tasks.fail(task_id, message[:400])
    row = tasks.get(task_id)
    escalated = None
    # Two materially different failures mean the class is wrong, not the task.
    if row["retry_count"] >= 2 and cls in ("DET", "A", "B"):
        escalated = agents.escalate(cls, f"{row['retry_count']} failures on {task_id}")
        tasks.update(task_id, model_class=escalated["model_class"])
    if session_id:
        sessions.log(session_id, "failure", f"{task_id} {status}: {message[:150]}")
    return {"task_id": task_id, "status": status, "error": error_id,
            "escalated_to": escalated["model_class"] if escalated else None,
            "detail": message[:300]}


def capability_report() -> dict:
    """What this machine can actually execute right now — measured.

    The skill registry extends this existing machine report; it does not create
    a second capability control plane.  Availability is derived from the same
    measured executor facts already used by the worker.
    """
    from . import skills
    report = {
        "ollama": ollama_available(),
        "ollama_model": db.get_meta("ollama_model", "llama3.1:8b"),
        "cloud_worker": bool(cloud_command()),
        "cloud_worker_cmd": cloud_command() or "not configured",
        "allowlisted_prefixes": len(allowed_commands()),
        "paused": router.is_paused(),
        "safe_mode": router.is_safe_mode(),
        "governor": metrics.budget_status()["governor"],
    }
    report["skills"] = skills.report(report)
    return report
