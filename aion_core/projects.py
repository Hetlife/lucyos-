"""Companies and the projects inside them.

A company is one row in `workspaces`; every task, memory, approval and money
row already names a project, and each project belongs to exactly one company.
This module answers three questions for the rest of LucyOS: does this project
exist, what limits apply to it, and may this task run right now.

Limits narrow, never widen: a project is held to its own limits and to its
company's.  A project nobody registered is held, not guessed at.

Separation here is by scope inside one database.  It stops LucyOS mixing
companies up; it does not stop a program with access to the files from reading
them.  Encrypted storage per company is Phase S.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import agents, db, security, util

PERSONAL = "personal"
STATUSES = ("ACTIVE", "PAUSED", "ARCHIVED")
DATA_CLASSES = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET")
MODEL_CLASSES = ("DET", "A", "B", "C")
EXECUTORS = ("DET", "ollama", "auxiliary", "cloud")
# Older definition files name the program instead of the slot it fills.
_EXECUTOR_ALIASES = {"claude-code": "cloud"}
# Enforced limits.  Everything in RECORDED is kept for people to read and is
# never checked, so `show` lists it apart.
LIMITS = ("max_model_class", "daily_cap_inr", "monthly_cap_inr", "data_class_ceiling",
          "allowed_executors", "approval_required_kinds")
RECORDED = ("standing_scope", "schedules", "knowledge_roots", "repos")

HOLD = "COMPANY_HOLD: "
_REPO = Path(__file__).resolve().parents[1]
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
# Ids LucyOS uses for its own records, which mention every company's work.
_BUILT_IN = {"default", "lucyos"}


def _check_id(value: str, what: str) -> str:
    if not _ID.fullmatch(value or ""):
        raise ValueError(f"{what} id must be 1-48 lowercase letters, digits or hyphens: {value!r}")
    return value


# ---------------------------------------------------------------- limits

def check_policy(policy: dict) -> dict:
    """Return a normalised copy.  An unknown name is refused: a misspelt limit
    that is silently kept would look like protection and be none."""
    if not isinstance(policy, dict):
        raise ValueError("limits must be a JSON object")
    out = {}
    for key, value in policy.items():
        if key in RECORDED:
            out[key] = value
        elif key == "max_model_class":
            out[key] = _one_of(key, value, MODEL_CLASSES)
        elif key == "data_class_ceiling":
            out[key] = _one_of(key, value, DATA_CLASSES)
        elif key in ("daily_cap_inr", "monthly_cap_inr"):
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(value) or value < 0:
                raise ValueError(f"{key} must be a number, zero or more")
            out[key] = value
        elif key == "allowed_executors":
            out[key] = [_one_of(key, _EXECUTOR_ALIASES.get(v, v), EXECUTORS)
                        for v in _strings(key, value)]
        elif key == "approval_required_kinds":
            out[key] = _strings(key, value)
        else:
            raise ValueError(f"unknown limit {key!r}; use one of {', '.join(LIMITS)}")
    return out


def _one_of(key: str, value, allowed: tuple) -> str:
    if value not in allowed:
        raise ValueError(f"{key} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def _strings(key: str, value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{key} must be a list of words")
    return value


def parse_limits(pairs: list[str]) -> dict:
    """`name=value` words from the command line; an empty value removes a limit."""
    out = {}
    for pair in pairs:
        key, sep, text = pair.partition("=")
        if not sep or key not in LIMITS:
            raise ValueError(f"expected <limit>=<value> with one of {', '.join(LIMITS)}: {pair!r}")
        if not text:
            out[key] = None
        elif key.endswith("_inr"):
            try:
                out[key] = float(text)
            except ValueError:
                raise ValueError(f"{key} must be a number") from None
        elif key in ("allowed_executors", "approval_required_kinds"):
            out[key] = [v.strip() for v in text.split(",") if v.strip()]
        else:
            out[key] = text
    return out


# ---------------------------------------------------------------- records

def company(workspace_id: str):
    row = db.connect().execute(
        "SELECT * FROM workspaces WHERE workspace_id=?", (workspace_id,)).fetchone()
    if row is None:
        raise ValueError(f"no such company {workspace_id!r}; see `aion company list`")
    return row


def find(project_id: str):
    return db.connect().execute(
        "SELECT * FROM projects WHERE project_id=?", (project_id or "",)).fetchone()


def require(project_id: str) -> str:
    """The registered id, or a refusal that says how to register it."""
    row = find(project_id)
    if row is None:
        raise ValueError(f"no such project {project_id!r}; create it first with "
                         f"`aion project create <id> --company <company>`")
    return row["project_id"]


def is_personal(project_id: str) -> bool:
    row = find(project_id)
    return row is not None and company(row["workspace_id"])["kind"] == PERSONAL


def companies() -> list:
    return db.connect().execute("SELECT * FROM workspaces ORDER BY workspace_id").fetchall()


def in_company(workspace_id: str) -> list:
    return db.connect().execute(
        "SELECT * FROM projects WHERE workspace_id=? ORDER BY project_id",
        (workspace_id,)).fetchall()


def create_company(workspace_id: str, name: str = "") -> str:
    _check_id(workspace_id, "company")
    if db.connect().execute("SELECT 1 FROM workspaces WHERE workspace_id=?",
                            (workspace_id,)).fetchone():
        raise ValueError(f"company {workspace_id!r} already exists")
    _insert("workspaces", workspace_id=workspace_id, name=security.redact(name or workspace_id))
    db.log_event("owner", "company.create", workspace_id)
    return workspace_id


def create_project(project_id: str, workspace_id: str, name: str = "", objective: str = "") -> str:
    _check_id(project_id, "project")
    company(workspace_id)
    existing = find(project_id)
    if existing:
        raise ValueError(f"project {existing['project_id']!r} already exists in "
                         f"{existing['workspace_id']}; `aion project move` changes its company")
    _insert("projects", project_id=project_id, workspace_id=workspace_id,
            name=security.redact(name or project_id), objective=security.redact(objective))
    db.log_event("owner", "project.create", project_id, workspace_id)
    return project_id


def rename(table: str, ref: str, name: str) -> None:
    """Change the display name.  The id never changes, so links to it keep working."""
    if not name.strip():
        raise ValueError("a name is required")
    _editable(table, ref)
    _update(table, ref, name=security.redact(name.strip()))
    db.log_event("owner", "name.set", ref, name)


def move_project(project_id: str, workspace_id: str) -> None:
    """Move a project, with its whole history, to another company."""
    row = _editable("projects", require(project_id))
    if row["project_id"].lower() in _BUILT_IN:
        raise ValueError(f"{row['project_id']} is LucyOS's own project and stays in {PERSONAL}")
    company(workspace_id)
    _update("projects", row["project_id"], workspace_id=workspace_id)
    db.log_event("owner", "project.move", row["project_id"],
                 f"{row['workspace_id']}->{workspace_id}")


def set_limits(table: str, ref: str, changes: dict) -> dict:
    row = _editable(table, ref)
    policy = json.loads(row["policy_json"])
    policy.update(changes)
    policy = check_policy({k: v for k, v in policy.items() if v is not None})
    _update(table, ref, policy_json=json.dumps(policy, sort_keys=True))
    db.log_event("owner", "limits.set", ref, json.dumps(changes, sort_keys=True))
    return policy


def set_status(table: str, ref: str, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if status == "ARCHIVED" and (ref == PERSONAL or ref.lower() in _BUILT_IN):
        raise ValueError(f"{ref} is LucyOS's own and cannot be archived")
    _row(table, ref)
    _update(table, ref, status=status)
    db.log_event("owner", "status.set", ref, status)


_KEYS = {"workspaces": "workspace_id", "projects": "project_id"}


def _row(table: str, ref: str):
    return company(ref) if table == "workspaces" else find(require(ref))


def _editable(table: str, ref: str):
    row = _row(table, ref)
    # A definition whose file is gone no longer owns the row.
    if row["definition_path"] and (_REPO / row["definition_path"]).is_file():
        raise ValueError(f"{ref} is defined in {row['definition_path']}; "
                         "change that file, then run `aion project sync`")
    return row


def _insert(table: str, **values) -> None:
    values.update(created_at=util.now(), updated_at=util.now())
    conn = db.connect()
    with conn:
        conn.execute(f"INSERT INTO {table}({','.join(values)}) "
                     f"VALUES({','.join('?' * len(values))})", list(values.values()))


def _update(table: str, ref: str, **values) -> None:
    values["updated_at"] = util.now()
    conn = db.connect()
    with conn:
        conn.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in values)} "
                     f"WHERE {_KEYS[table]}=?", [*values.values(), ref])


# ---------------------------------------------------------------- definition files

def sync(repo: Path = _REPO) -> dict:
    """Register COMPANIES/*/workspace.json and PROJECTS/*/project.json.

    Optional: companies made with `aion company create` need no file.  Every
    file is checked before anything is written, and a second run changes
    nothing.  Status is only set the first time, so pausing a project here is
    not undone by the next sync.
    """
    wanted = []
    for path in sorted(repo.glob("COMPANIES/*/workspace.json")):
        doc = _load(path, "workspace_id")
        if doc["workspace_id"] == PERSONAL:
            raise ValueError(f"{path}: {PERSONAL} is built in")
        wanted.append(("workspaces", doc["workspace_id"], dict(
            name=str(doc.get("name") or doc["workspace_id"]),
            policy_json=json.dumps(check_policy(doc.get("policy") or {}), sort_keys=True),
            definition_path=path.relative_to(repo).as_posix()), doc.get("status")))
    known = {r["workspace_id"] for r in companies()} | {ref for _, ref, _, _ in wanted}
    for path in sorted(repo.glob("PROJECTS/*/project.json")):
        doc = _load(path, "project_id")
        if doc["project_id"] in _BUILT_IN:
            raise ValueError(f"{path}: {doc['project_id']} is built in")
        if doc.get("workspace_id") not in known:
            raise ValueError(f"{path}: unknown company {doc.get('workspace_id')!r}")
        wanted.append(("projects", doc["project_id"], dict(
            workspace_id=doc["workspace_id"], name=str(doc.get("name") or doc["project_id"]),
            objective=str(doc.get("objective") or ""),
            policy_json=json.dumps(check_policy(doc.get("policy") or {}), sort_keys=True),
            definition_path=path.relative_to(repo).as_posix()), doc.get("status")))

    result = {"added": [], "changed": [], "unchanged": []}
    conn = db.connect()
    with conn:
        for table, ref, values, status in wanted:
            row = conn.execute(f"SELECT * FROM {table} WHERE {_KEYS[table]}=?", (ref,)).fetchone()
            if row is None:
                values = dict(values, status=_one_of("status", status or "ACTIVE", STATUSES),
                              created_at=util.now(), updated_at=util.now())
                values[_KEYS[table]] = ref
                conn.execute(f"INSERT INTO {table}({','.join(values)}) "
                             f"VALUES({','.join('?' * len(values))})", list(values.values()))
                result["added"].append(ref)
            elif not row["definition_path"] and json.loads(row["policy_json"]):
                raise ValueError(f"{ref} already has limits set here; clear them with "
                                 f"`limits {ref} <name>=` before {values['definition_path']} takes over")
            elif any(row[k] != v for k, v in values.items()):
                conn.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in values)}, "
                             f"updated_at=? WHERE {_KEYS[table]}=?",
                             [*values.values(), util.now(), ref])
                result["changed"].append(ref)
            else:
                result["unchanged"].append(ref)
    for ref in result["added"] + result["changed"]:
        db.log_event("owner", "definition.sync", ref)
    return result


def _load(path: Path, key: str) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get(key) != path.parent.name:
            raise ValueError(f"{key} must match its folder name {path.parent.name!r}")
        _check_id(doc[key], "folder")
        check_policy(doc.get("policy") or {})
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    return doc


# ---------------------------------------------------------------- spend

def spend(*, project_id: str | None = None, workspace_id: str | None = None,
          period: str = "day") -> float:
    """Recorded model cost.  Usage reaches a project through its task."""
    where, ref = (("p.project_id", project_id) if project_id is not None
                  else ("p.workspace_id", workspace_id))
    col, now = ("u.day", util.today()) if period == "day" else ("u.month", util.month())
    return round(db.connect().execute(
        "SELECT COALESCE(SUM(u.cost_inr),0) FROM model_usage u "
        "JOIN tasks t ON t.task_id=u.task_id JOIN projects p ON p.project_id=t.project "
        f"WHERE {where}=? AND {col}=?", (ref, now)).fetchone()[0], 2)


def money(workspace_id: str) -> dict:
    """One company's ACTUAL money.  Never adds in another company's."""
    rows = {r["kind"]: r["s"] for r in db.connect().execute(
        "SELECT f.kind, SUM(f.amount_inr) s FROM finance f "
        "JOIN projects p ON p.project_id=f.project "
        "WHERE p.workspace_id=? AND f.stage='ACTUAL' GROUP BY f.kind", (workspace_id,))}
    revenue, cost = rows.get("revenue", 0.0), rows.get("cost", 0.0)
    return {"revenue_inr": round(revenue, 2), "cost_inr": round(cost, 2),
            "net_inr": round(revenue - cost, 2)}


# ---------------------------------------------------------------- may this run?

def _scopes(project_id: str) -> list[tuple[str, dict, dict, dict]]:
    """(label, row, limits, spend selector) for the project, then its company."""
    project = find(project_id)
    if project is None:
        return []
    owner = company(project["workspace_id"])
    return [
        (f"project {project['project_id']}", project, json.loads(project["policy_json"]),
         {"project_id": project["project_id"]}),
        (f"company {owner['workspace_id']}", owner, json.loads(owner["policy_json"]),
         {"workspace_id": owner["workspace_id"]}),
    ]


def allows_executor(project_id: str, executor: str) -> bool:
    scopes = _scopes(project_id)
    return bool(scopes) and all(executor in limits.get("allowed_executors", EXECUTORS)
                                for _, _, limits, _ in scopes)


def needs_owner(task) -> bool:
    """True when this kind of work must be approved and has not been."""
    return not task["approval_id"] and any(
        task["kind"] in limits.get("approval_required_kinds", ())
        for _, _, limits, _ in _scopes(task["project"]))


def hold_reason(task, executors: list[str]) -> str | None:
    """Why this task may not run now, or None.

    `executors` are the ones that could do this task on this machine.
    """
    scopes = _scopes(task["project"])
    if not scopes:
        return f"{HOLD}project {task['project']!r} is not registered"
    cls = task["model_class"] or "B"
    data_class = str(task["data_class"] or "").strip().upper()
    paid = any(e == "cloud" for e in executors) and not {"DET", "ollama"} & set(executors)
    for label, row, limits, selector in scopes:
        if row["status"] != "ACTIVE":
            return f"{HOLD}{label} is {row['status'].lower()}"
        top = limits.get("max_model_class")
        if top and cls in MODEL_CLASSES and not task["exec_command"] \
                and agents.ORDER.index(cls) > agents.ORDER.index(top):
            return f"{HOLD}class {cls} work is above the class {top} limit of {label}"
        ceiling = limits.get("data_class_ceiling")
        if ceiling and (data_class not in DATA_CLASSES
                        or DATA_CLASSES.index(data_class) > DATA_CLASSES.index(ceiling)):
            return f"{HOLD}{data_class or 'unlabelled'} data is above the {ceiling} limit of {label}"
        for key, period in (("daily_cap_inr", "day"), ("monthly_cap_inr", "month")):
            if paid and key in limits:
                used = spend(period=period, **selector)
                if used >= limits[key]:
                    return (f"{HOLD}{label} has used INR {used:g} of its INR {limits[key]:g} "
                            f"{'daily' if period == 'day' else 'monthly'} limit")
    if executors and not any(allows_executor(task["project"], e) for e in executors):
        return f"{HOLD}no permitted executor for {task['project']} ({', '.join(executors)} not allowed)"
    return None


# ---------------------------------------------------------------- owner views

def _render_limits(row) -> list[str]:
    policy = json.loads(row["policy_json"])
    lines = [f"  {k}: {', '.join(policy[k]) if isinstance(policy[k], list) else policy[k]}"
             for k in LIMITS if k in policy] or ["  none set"]
    noted = [k for k in RECORDED if k in policy]
    return ["Limits:", *lines] + ([f"Recorded only, not enforced: {', '.join(noted)}"] if noted else [])


def render_company(workspace_id: str) -> str:
    row, cash = company(workspace_id), money(workspace_id)
    lines = [f"{row['name']} ({workspace_id}) · {row['status']}",
             f"Real money: INR {cash['revenue_inr']} in, INR {cash['cost_inr']} out, "
             f"INR {cash['net_inr']} net",
             f"Model spend recorded: INR {spend(workspace_id=workspace_id)} today, "
             f"INR {spend(workspace_id=workspace_id, period='month')} this month",
             *_render_limits(row), "Projects:"]
    lines += [f"  {p['project_id']} · {p['status']} · {p['name']}"
              for p in in_company(workspace_id)] or ["  none yet"]
    return security.redact("\n".join(lines))


def render_project(project_id: str) -> str:
    row = find(require(project_id))
    ref = row["project_id"]
    return security.redact("\n".join([
        f"{row['name']} ({ref}) · {row['status']} · company {row['workspace_id']}",
        f"Objective: {row['objective'] or 'not recorded'}",
        f"Model spend recorded: INR {spend(project_id=ref)} today, "
        f"INR {spend(project_id=ref, period='month')} this month",
        *_render_limits(row),
        f"The limits of {row['workspace_id']} also apply: `aion company show {row['workspace_id']}`"]))
