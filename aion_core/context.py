"""Task-specific context packets.

A worker gets only what its task needs: the objective, the current state, the
relevant files, the recent failures and the success criteria — never the whole
repository or the whole chat history.  This is the main token-waste control.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess

from . import agents, db, errors, memory, projects, resume, security, sessions, tasks, util


def build(task_id: str, *, module: str | None = None,
          budget_bytes: int | None = None, since: str | None = None,
          json_output: bool = False) -> str:
    if budget_bytes is not None and budget_bytes < 0:
        raise ValueError("context budget must be non-negative")
    if module is None and (budget_bytes is not None or since is not None):
        raise ValueError("--budget-bytes and --since require --module")
    row = tasks.get(task_id)
    if row is None:
        return _output(security.redact(f"no such task {task_id}"), json_output)
    # The resume point is one free-text note about everything LucyOS is doing.
    # It may name another company, so company work never receives it.
    r = (resume.load() if projects.is_personal(row["project"])
         else {"current_state": "not shared with company work", "bottleneck": "not shared"})
    related = memory.search(row["title"], limit=5, project=row["project"])
    recent_errs = db.connect().execute(
        "SELECT error_id, kind, message FROM errors WHERE task_id=? OR component=? "
        "ORDER BY created_at DESC LIMIT 3", (task_id, row["project"])).fetchall()
    route = agents.route(row["model_class"].lower() if row["model_class"] else "code",
                         complexity=min(5, row["priority"] + 1))
    # The worker prepends the full executing-model instruction block. Repeating
    # that block in WHY IT MATTERS duplicates context without adding evidence.
    # Canonical AION SQLite keeps the original unmodified description.
    description = row["description"] or "not recorded"
    marker = "PROMPT FOR THE EXECUTING MODEL:"
    if marker in description:
        background, _, instruction = description.partition(marker)
        digest = hashlib.sha256(instruction.strip().encode("utf-8")).hexdigest()[:16]
        description = ((background.strip() + " " if background.strip() else "")
                       + "[Full executing-model instructions supplied separately "
                         "by the existing AION worker; SHA256 prefix " + digest + "]")
    lines = [
        f"# WORK ORDER {task_id}",
        "",
        f"TASK_ID: {task_id}",
        f"OBJECTIVE: {row['title']}",
        f"WHY IT MATTERS: {description}",
        f"PROJECT: {row['project']}",
        f"STATUS: {row['status']}   PRIORITY: {row['priority']}   VALUE: {tasks.value(row)}",
        f"ASSIGNED CLASS: {row['model_class']} (router suggests {route['model_class']}: {route['reason']})",
        "",
        "## CURRENT STATE",
        r.get("current_state", "not recorded"),
        f"Bottleneck: {r.get('bottleneck', 'not identified')}",
        "",
        "## FILES",
        row["output_location"] or "not specified",
        "",
        "## SUCCESS CRITERIA",
        row["success_criteria"] or "not recorded — define before claiming DONE",
        "",
        "## VALIDATION METHOD",
        row["validation_method"] or "run the repo test suite and record the command + result",
        "",
        "## CONSTRAINTS",
        "- Do not mark DONE without evidence (a command run, a measurement, an observation).",
        "- Never write a credential into shared state, git, logs or WhatsApp.",
        "- Tier-3 actions (spend, contracts, credentials, irreversible changes) need an approval id.",
        "- Escalate after two materially different failures instead of looping.",
        "",
        "## RELEVANT MEMORY",
    ]
    lines += [f"- {m['memory_id']} [{m['confidence']}] {m['title']}" for m in related] or ["- none"]
    lines += ["", "## RECENT FAILURES"]
    lines += [f"- {e['error_id']} ({e['kind']}) {e['message'][:120]}" for e in recent_errs] or ["- none"]
    lines += ["", "## RETURN THIS RESULT PACKET", "",
              "STATUS / ACTIONS / FILES_CHANGED / TESTS / RESULTS / BLOCKERS / NEXT_ACTION",
              "Use these seven field names exactly. Put unresolved failures in BLOCKERS; "
              "put the exact resume step in NEXT_ACTION. Do not add alternate field names.", ""]
    if module is not None:
        sections = _repo_sections(module, budget_bytes, since)
        offset = lines.index("## SUCCESS CRITERIA")
        lines[offset:offset] = sections
    return _output(security.redact("\n".join(lines)), json_output)


def _output(packet: str, json_output: bool) -> str:
    # Redact before JSON encoding so escaping cannot hide credentials.
    return json.dumps({"context": packet}, ensure_ascii=False) if json_output else packet


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=repo, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("context git query unavailable or timed out") from None
    if result.returncode:
        raise ValueError("context git query failed (repository or revision unavailable)")
    return result.stdout


def _repo_sections(module: str, budget_bytes: int | None, since: str | None) -> list[str]:
    repo = Path(__file__).resolve().parents[1]
    if not re.fullmatch(r"[a-z][a-z0-9_.-]*", module):
        raise ValueError("invalid context module name")
    manifest = util.read_json(repo / ".lucy/architecture/modules" / (module + ".json"))
    if not isinstance(manifest, dict) or manifest.get("module") != module:
        raise ValueError("context module manifest unavailable or invalid")
    excluded = [".lucy/planning/**", ".lucy/archive/**", "directives/**",
                "docs/internal/**", ".lucy/handoffs/**"]
    if module.startswith("kernel."):
        excluded.append("business/**")

    def allowed(path: Path) -> bool:
        return (not path.is_symlink() and path.is_file()
                and repo in path.resolve().parents
                and not any(path.relative_to(repo).as_posix().startswith(x[:-2])
                            for x in excluded))

    def expand(patterns: list[str]) -> list[str]:
        found = set()
        for pattern in patterns:
            if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
                raise ValueError("invalid context manifest path")
            found.update(p.relative_to(repo).as_posix() for p in repo.glob(pattern) if allowed(p))
        return sorted(found)

    owned = expand(manifest["owned_files"])
    tests = set(expand(manifest["tests"]))
    modules = {p[:-3].replace("/", ".") for p in owned if p.endswith(".py")}
    for path in sorted((repo / "tests").rglob("test*.py")):
        if not allowed(path):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeError):
            continue
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    package = path.relative_to(repo).parts[:-1]
                    base = ".".join((*package[:len(package) - node.level + 1], base)).strip(".")
                imports.add(base)
                imports.update(base + "." + a.name for a in node.names)
        if modules & imports:
            tests.add(path.relative_to(repo).as_posix())
    budget = min(200 * 1024, budget_bytes if budget_bytes is not None else 200 * 1024)
    listed, deferred, used = [], [], 0
    for name in owned:
        path = repo / name
        size = path.stat().st_size
        if len(listed) >= 10 or used + size > budget:
            deferred.append(name)
            continue
        listed.append(f"- {name} ({size} bytes, sha256 {util.sha256_file(path)[:12]})")
        used += size
    watermark = since if since is not None else db.get_meta("last_high_model_reviewed_commit", "")
    changed = []
    if watermark:
        commit = _git(repo, "rev-parse", "--verify", "--end-of-options",
                      watermark + "^{commit}").strip()
        names = _git(repo, "diff", "--name-only", "-z", commit, "HEAD", "--").split("\0")
        # Match patterns too: deleted owned files no longer appear in glob results.
        changed = sorted(n for n in names if n and any(
            Path(n).match(pattern) for pattern in manifest["owned_files"]))
    try:
        canonical = _git(repo, "rev-parse", "--verify", "origin/main").strip()
    except ValueError:
        # Shallow CI checkouts (pull_request events) never fetch origin/main.
        canonical = "(unavailable: origin/main not fetched)"
    branch = _git(repo, "branch", "--show-current").strip() or "(detached)"
    dirty = _git(repo, "status", "--porcelain", "-z", "--no-renames").split("\0")
    test_names = [p[:-3].replace("/", ".") for p in sorted(tests) if p.endswith(".py")]
    lines = [f"## MODULE {module}", manifest["purpose"],
             "Public seam: " + ", ".join(manifest["public_api"]),
             "Invariants: " + "; ".join(manifest["invariants"]),
             "Risk: " + manifest["risk_level"],
             "ADRs: " + (", ".join(manifest["adrs"]) or "none"),
             "", "## OWNED FILES", f"Selected {len(listed)} files / {used} bytes (limit 10 / {budget}).",
             "Index only; file contents are not embedded.", *(listed or ["- none"]),
             "", "## TESTS", *["- " + p for p in sorted(tests)],
             "", "## NEIGHBOURS", ", ".join(manifest["allowed_dependencies"]) or "none",
             "", f"## DELTA SINCE {watermark or '(no watermark)'}",
             *(["- " + p for p in changed] or ["- none"]),
             "", "## EXCLUDED", *["- " + p for p in excluded],
             "- Other modules' files (except test pointers above).",
             *["- " + p + " (budget exceeded; path only, no content)" for p in deferred],
             "", "## CANONICAL", f"origin/main: {canonical}", f"Branch: {branch}",
             f"Dirty count: {sum(bool(p) for p in dirty)}",
             "", "## ROLLBACK / COMMANDS",
             "python3 -m unittest " + " ".join(shlex.quote(t) for t in test_names) + " -v",
             "python3 -m unittest discover -s tests -t . -q", "./aion scan .",
             "python3 scripts/check_portability.py",
             "python3 scripts/verify_authority.py strict --base origin/main --branch " + shlex.quote(branch),
             "python3 scripts/verify_authority.py anti-dup --base origin/main",
             "Rollback: git revert <task-commit-sha> (owner-controlled after merge).", ""]
    return lines

    return security.redact("\n".join(lines))


# Prompt work-order coordination ------------------------------------------------

from dataclasses import dataclass
from typing import Iterable, Mapping


STATUSES = ("PENDING", "PROCESSING", "COMPLETED", "BLOCKED", "CANCELLED", "ARCHIVED")
FINAL_STATUSES = {"COMPLETED", "CANCELLED"}
REQUIRED_FIELDS = (
    "prompt_id", "title", "created_at", "created_by", "project", "objective",
    "source_context", "required_inputs", "execution_instructions", "authority_limits",
    "success_criteria", "expected_output", "status", "linked_task_id", "linked_session_id",
    "starting_git_sha", "final_git_sha", "result_summary", "evidence", "archive_status",
)

class PromptOrderError(ValueError):
    pass

@dataclass(frozen=True)
class Selection:
    action: str
    prompt_id: str | None
    reason: str


def _ids(items: Iterable[Mapping]) -> list[str]:
    return [str(x.get("prompt_id", "")).strip() for x in items if str(x.get("prompt_id", "")).strip()]


def validate_work_order(order: Mapping) -> list[str]:
    errors: list[str] = []
    missing = [k for k in REQUIRED_FIELDS if k not in order]
    if missing:
        errors.append("missing:" + ",".join(missing))
    status = str(order.get("status", "")).upper()
    if status not in STATUSES:
        errors.append("invalid-status:" + status)
    prompt_id = str(order.get("prompt_id", ""))
    if not prompt_id.startswith("PRM-"):
        errors.append("invalid-prompt-id")
    if status in {"PROCESSING", "COMPLETED", "ARCHIVED"}:
        if not str(order.get("linked_task_id", "")).startswith("TASK-"):
            errors.append("missing-task-link")
        if not str(order.get("linked_session_id", "")).startswith("SES-"):
            errors.append("missing-session-link")
    if status == "ARCHIVED" and not order.get("archive_receipt"):
        errors.append("archive-receipt-required")
    return errors


def verify_links(order: Mapping) -> list[str]:
    """Verify task/session pointers against canonical AION SQLite through existing APIs."""
    errors: list[str] = []
    task_id = str(order.get("linked_task_id", "")).strip()
    session_id = str(order.get("linked_session_id", "")).strip()
    if task_id and tasks.get(task_id) is None:
        errors.append("unknown-task:" + task_id)
    if session_id and not sessions.summary(session_id):
        errors.append("unknown-session:" + session_id)
    return errors


def select_startup(processing: Iterable[Mapping], pending: Iterable[Mapping], requested_id: str | None = None) -> Selection:
    """Apply startup anti-duplication rules without executing anything."""
    proc = _ids(processing)
    if len(proc) > 1:
        raise PromptOrderError("multiple PROCESSING prompts require reconciliation")
    if len(proc) == 1:
        return Selection("RESUME", proc[0], "exactly one prompt is already processing")
    pend = _ids(pending)
    if requested_id:
        if requested_id not in pend:
            return Selection("NONE", None, "requested prompt is not pending")
        return Selection("START", requested_id, "explicitly requested pending prompt")
    return Selection("NONE", None, "no processing prompt and no explicit pending selection")


def transition(order: Mapping, new_status: str, *, task_id: str = "", session_id: str = "", receipt: Mapping | None = None) -> dict:
    """Return a transitioned copy; caller persists/moves the coordination artifact."""
    current = str(order.get("status", "")).upper()
    new_status = new_status.upper()
    allowed = {
        "PENDING": {"PROCESSING", "BLOCKED", "CANCELLED"},
        "PROCESSING": {"COMPLETED", "BLOCKED", "CANCELLED"},
        "BLOCKED": {"PROCESSING", "CANCELLED"},
        "COMPLETED": {"ARCHIVED"},
        "CANCELLED": {"ARCHIVED"},
        "ARCHIVED": set(),
    }
    if current not in allowed or new_status not in allowed[current]:
        raise PromptOrderError(f"invalid transition {current}->{new_status}")
    out = dict(order)
    out["status"] = new_status
    if task_id:
        out["linked_task_id"] = task_id
    if session_id:
        out["linked_session_id"] = session_id
    if new_status == "PROCESSING":
        if not out.get("linked_task_id") or not out.get("linked_session_id"):
            raise PromptOrderError("PROCESSING requires existing task and session links")
        link_errors = verify_links(out)
        if link_errors:
            raise PromptOrderError("; ".join(link_errors))
    if new_status == "COMPLETED":
        if not str(out.get("result_summary", "")).strip() or not out.get("evidence"):
            raise PromptOrderError("COMPLETED requires result_summary and evidence")
    if new_status == "ARCHIVED":
        if current not in FINAL_STATUSES:
            raise PromptOrderError("only completed/cancelled prompts may archive")
        if not receipt:
            raise PromptOrderError("archive receipt required")
        out["archive_receipt"] = dict(receipt)
        out["archive_status"] = "ARCHIVED"
    return out


def build_receipt(order: Mapping, *, tests: list[str], outputs: list[str], unresolved_blockers: list[str], resume_pointer: str) -> dict:
    return {
        "final_status": str(order.get("status", "")),
        "task_id": str(order.get("linked_task_id", "")),
        "session_id": str(order.get("linked_session_id", "")),
        "starting_git_sha": str(order.get("starting_git_sha", "")),
        "final_git_sha": str(order.get("final_git_sha", "")),
        "tests": list(tests),
        "outputs": list(outputs),
        "unresolved_blockers": list(unresolved_blockers),
        "resume_pointer": resume_pointer,
        "archived_at": util.now(),
    }


# Reuse AION task authority and context semantics; this is a narrow, read-only
# handoff format, not a new agent/task registry or an executor.
LUCY_STABLE_PREFIX = (
    "LUCY HARNESS v1. Source of truth: canonical AION SQLite and approved repo.\n"
    "One task; one resource owner/lease. No inferred owner approvals.\n"
    "Model text is a proposal: VERIFYING, never self-attested PASS.\n"
    "Do not reveal secrets, private reasoning, or transmit whole repositories.\n"
    "Do not modify protected paths, exceed scope, switch paid providers, or retry unchanged failures.\n"
    "Return Lucy Envelope v1 with test evidence, blocker and one next action.\n"
)


def compile_agent_packet(task_id: str, *, role: str, slices=(),
                         budget_bytes: int = 8192,
                         expected_sha: str | None = None) -> dict:
    """Produce a bounded, SHA-pinned handoff using existing AION tasks.

    slices: iterable of (repo-relative file path, first line, last line).
    Never expands globs, follows symlinks, or fetches whole-repo context.
    """
    import hashlib
    from itertools import islice
    if role not in {"deterministic", "cheap", "specialist", "reviewer"}:
        raise ValueError("unsupported agent capability role")
    if not 2048 <= budget_bytes <= 16384:
        raise ValueError("context budget must be between 2048 and 16384 bytes")
    row = tasks.get(task_id)
    if row is None:
        raise ValueError("unknown canonical AION task")
    repo = Path(__file__).resolve().parents[1]
    sha = _git(repo, "rev-parse", "HEAD").strip()
    if expected_sha is not None and expected_sha != sha:
        raise ValueError("context source SHA changed; regenerate packet")
    segments = list(slices)
    if len(segments) > 6:
        raise ValueError("too many file slices")
    selected = []
    for rel, first, last in segments:
        path = Path(rel)
        if (not isinstance(first, int) or isinstance(first, bool)
                or not isinstance(last, int) or isinstance(last, bool)
                or first < 1 or last < first or last - first >= 80):
            raise ValueError("invalid or excessive file slice")
        if (path.is_absolute() or ".." in path.parts
                or not str(path) or str(path).startswith(".")
                or any(piece.startswith(".") for piece in path.parts)
                or path.suffix not in {".py", ".js", ".ts", ".json", ".md", ".txt"}):
            raise ValueError("file slice outside permitted source scope")
        source = repo / path
        if (source.is_symlink() or not source.is_file()
                or repo not in source.resolve().parents
                or source.stat().st_size > 128 * 1024):
            raise ValueError("source file missing, unsafe or oversized")
        with source.open(encoding="utf-8") as stream:
            fragment = "".join(islice(stream, first - 1, last))
        if not fragment:
            raise ValueError("file slice empty")
        if security.scan_text(fragment):
            raise ValueError("source slice contains credential-like content")
        selected.append({"path": path.as_posix(), "start": first, "end": last,
                         "sha256": util.sha256_file(source), "content": fragment})
    # Required safety, acceptance, and verification text is never trimmed.
    acceptance = {"success_criteria": row["success_criteria"] or "",
                  "validation_method": row["validation_method"] or ""}
    dynamic = {
        "task_id": task_id, "role": role, "source_sha": sha,
        "project": row["project"], "status": row["status"],
        "title": row["title"], "description": row["description"] or "",
        "dependencies": row["dependencies"] or "",
        "risk": row["risk"], "model_class": row["model_class"],
        "acceptance": acceptance, "file_slices": selected,
        "permissions": "read-only context; changes require canonical AION lease and allowed scope",
        "evidence_rule": "AION verifier must independently validate work before PASS",
    }
    packet = {"schema": "lucy-context/1", "stable_prefix": LUCY_STABLE_PREFIX,
              "dynamic": dynamic}
    raw = json.dumps(packet, sort_keys=True, ensure_ascii=False).encode("utf-8")
    if len(raw) > budget_bytes:
        raise ValueError("context exceeds budget; request smaller slices")
    if security.scan_text(raw.decode("utf-8")):
        raise ValueError("context contains credential-like content")
    packet["content_sha256"] = hashlib.sha256(raw).hexdigest()
    packet["bytes_before_digest"] = len(raw)
    return packet


def agent_packet_is_fresh(packet: dict) -> bool:
    """Verify an unchanged bounded packet against HEAD AND working source files.

    Workers/dispatch adapters must call this before execution; it is intentionally
    read-only and does not assign permission.  Changed but uncommitted files
    invalidate the packet even when git HEAD remains the same.
    """
    import hashlib
    try:
        if (not isinstance(packet, dict)
                or set(packet) != {"schema", "stable_prefix", "dynamic",
                                   "content_sha256", "bytes_before_digest"}
                or packet["schema"] != "lucy-context/1"
                or packet["stable_prefix"] != LUCY_STABLE_PREFIX):
            return False
        dynamic = packet["dynamic"]
        if not isinstance(dynamic, dict) or not isinstance(dynamic.get("file_slices"), list):
            return False
        src = {"schema": packet["schema"], "stable_prefix": packet["stable_prefix"],
               "dynamic": dynamic}
        raw = json.dumps(src, sort_keys=True, ensure_ascii=False).encode("utf-8")
        if hashlib.sha256(raw).hexdigest() != packet["content_sha256"]:
            return False
        if len(raw) != packet["bytes_before_digest"] or len(raw) > 16384:
            return False
        repo = Path(__file__).resolve().parents[1]
        if dynamic["source_sha"] != _git(repo, "rev-parse", "HEAD").strip():
            return False
        for item in dynamic["file_slices"]:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                return False
            rel = Path(item["path"])
            path = repo / rel
            if (rel.is_absolute() or ".." in rel.parts or path.is_symlink()
                    or not path.is_file() or repo not in path.resolve().parents
                    or util.sha256_file(path) != item.get("sha256")):
                return False
        return True
    except (TypeError, ValueError, KeyError, OSError):
        return False
