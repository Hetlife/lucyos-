"""`aion` command line — the machine-side interface OpenClaw drives."""
from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
from pathlib import Path

from . import (agents, approvals, backup, bootstrap, config, db, errors, experiments, fable,
               health, memory, metrics, notebook, owner_setup, packets, reports, resume, router,
               security, seed, sessions, tasks, util, plan, worker, governor, handoff,
               milestones, deliveries, autonomy, learnrepo, projects)


def _print(text):
    print(text if isinstance(text, str) else json.dumps(text, indent=2, default=str))


class CliError(Exception):
    """A user-facing failure: printed as one line, never as a traceback."""


# Bridge-originated owner messages (OpenClaw -> lucyosctl/dispatcher -> here).
# The principal names who sent the message; it is an identifier for the audit
# trail, never authority. Authority stays with the strict APPROVE/DENY grammar
# in router.py and with whatever enrolled the caller (host access or SSH key).
BRIDGE_MAX_MESSAGE_BYTES = 512
_BRIDGE_PRINCIPAL = re.compile(r"[A-Za-z0-9_.:+@-]{1,64}")
_BRIDGE_KEY_ID = re.compile(r"[A-Za-z0-9_.:+/=@-]{1,128}")
_BRIDGE_VERB = re.compile(r"[a-z]{1,16}")


def _bridge_message(words: list[str]) -> str:
    """Validate a bridge message; refuse before anything is routed or stored."""
    if words and words[0] == "--":  # argparse leaves the separator on some versions
        words = words[1:]
    text = " ".join(words)
    if not text.strip():
        raise CliError("bridge message is empty")
    if not text.isprintable():  # newlines, tabs, control chars, lone surrogates
        raise CliError("bridge message contains a control character or newline")
    if len(text.encode("utf-8")) > BRIDGE_MAX_MESSAGE_BYTES:
        raise CliError(f"bridge message exceeds {BRIDGE_MAX_MESSAGE_BYTES} bytes")
    return text


def _bridge_whatsapp(args) -> str:
    if not (args.channel and args.principal):
        raise CliError("--channel and --principal are required together "
                       "(fail closed: unattributed bridge input is refused)")
    if not _BRIDGE_PRINCIPAL.fullmatch(args.principal):
        raise CliError("invalid --principal")
    if args.key_id is not None and not _BRIDGE_KEY_ID.fullmatch(args.key_id):
        raise CliError("invalid --key-id")
    text = _bridge_message(args.message)
    first = text.split(None, 1)[0]
    # Only a short lowercase word can be logged: a credential pasted as the
    # first word can never reach the event log through this field.
    verb = first if _BRIDGE_VERB.fullmatch(first) else "other"
    db.log_event("whatsapp", args.channel, args.principal,
                 f"verb={verb} key_id={args.key_id or '-'}")
    return router.handle(text, sender=f"{args.channel}:{args.principal}")


def _company_command(args) -> str:
    """`aion company ...` and `aion project ...`: the same verbs on two levels."""
    is_company = args.cmd == "company"
    table = "workspaces" if is_company else "projects"
    show = projects.render_company if is_company else projects.render_project
    if args.op == "list":
        return "\n".join(
            f"{c['workspace_id']} · {c['status']} · {c['name']}"
            + ("" if is_company else "".join(
                f"\n  {p['project_id']} · {p['status']} · {p['name']}"
                for p in projects.in_company(c["workspace_id"])))
            for c in projects.companies())
    if args.op == "sync":
        return json.dumps(projects.sync(), indent=2)
    if args.op == "create":
        if is_company:
            projects.create_company(args.id, args.name)
        else:
            projects.create_project(args.id, args.company, args.name, args.objective)
    elif args.op == "move":
        projects.move_project(args.id, args.company)
    elif args.op == "rename":
        projects.rename(table, args.id, args.name)
    elif args.op == "limits":
        projects.set_limits(table, args.id, projects.parse_limits(args.limit))
    elif args.op != "show":
        projects.set_status(table, args.id, {"pause": "PAUSED", "resume": "ACTIVE",
                                             "archive": "ARCHIVED"}[args.op])
    return show(args.id)


def main(argv=None) -> int:
    try:
        return _main(argv)
    except (tasks.TaskError, approvals.ApprovalError, packets.PacketError,
            security.SecretLeak, plan.PlanError, worker.Refused, ValueError,
            FileNotFoundError, CliError, experiments.ExperimentError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="aion", description="AION control layer")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create/repair the shared brain")
    sub.add_parser("boot", help="startup + resume loop")
    sub.add_parser("status", help="owner status summary")
    xs = sub.add_parser("execution-status", help="canonical task/evidence status for owner delivery")
    xs.add_argument("task_ids", nargs="*")
    sub.add_parser("today")
    sub.add_parser("money")
    sub.add_parser("blockers")
    sub.add_parser("errors")
    sub.add_parser("agents")
    sub.add_parser("report")
    sub.add_parser("sync-docs", help="regenerate markdown surfaces from the database")
    sub.add_parser("owner-setup", help="regenerate OWNER_SETUP_REQUIRED.md")
    sub.add_parser("fable-pack", help="build/refresh the Fable launch pack")
    sub.add_parser("fable-ready", help="run the Fable readiness test")
    fp = sub.add_parser("fable-phase", help="show or set the funding phase")
    fp.add_argument("phase", nargs="?", choices=["1", "2"])
    sub.add_parser("seed", help="seed the opening objective, decisions and task queue")
    bk = sub.add_parser("backup", help="create a backup and restore-test it")
    bk.add_argument("--verify-only", action="store_true")
    sb = sub.add_parser("secrets-backup", help="encrypted copy of private_state (passphrase from "
                        "LUCYOS_SECRETS_ESCROW_PASSPHRASE or a prompt; never scheduled)")
    sb.add_argument("--verify-only", action="store_true")
    sub.add_parser("openclaw-check", help="loopback reachability probe for an optional OpenClaw gateway")
    sub.add_parser("sevaa-reconcile", help="record newly verified-paid SEVAA payment links as revenue")
    sub.add_parser("export", help="write a portable archive of canonical state (no secrets)")
    im = sub.add_parser("import", help="verify and restore a portable archive into this AION_HOME")
    im.add_argument("archive", help="path to a lucyos-export-*.tar.gz")

    es = sub.add_parser("experiment-status", help="funnel counts and verdict for one experiment")
    es.add_argument("experiment_id")
    ed = sub.add_parser("experiment-decide", help="write RESULT.md once a verdict exists")
    ed.add_argument("experiment_id")
    mp = sub.add_parser("money-path", help="ordered real-world steps to real money")
    mp.add_argument("project", nargs="?", help="limit to one project; omit for all")

    t = sub.add_parser("tasks", help="list top tasks")
    t.add_argument("--limit", type=int, default=10)
    only = t.add_mutually_exclusive_group()
    only.add_argument("--project")
    only.add_argument("--company")

    for noun, parent in (("company", None), ("project", "company")):
        g = sub.add_parser(noun, help=f"create, limit, pause and inspect a {noun}")
        ops = g.add_subparsers(dest="op", required=True)
        ops.add_parser("list")
        new = ops.add_parser("create")
        new.add_argument("id")
        new.add_argument("--name", default="")
        for op in ("show", "pause", "resume", "archive"):
            ops.add_parser(op).add_argument("id")
        ren = ops.add_parser("rename", help="change the display name; the id stays")
        ren.add_argument("id")
        ren.add_argument("name")
        lim = ops.add_parser("limits", help="set limits, e.g. daily_cap_inr=100; NAME= removes one")
        lim.add_argument("id")
        lim.add_argument("limit", nargs="+", metavar="NAME=VALUE",
                         help=", ".join(projects.LIMITS))
        if parent:
            new.add_argument("--company", required=True)
            new.add_argument("--objective", default="")
            mv = ops.add_parser("move", help="move a project and its history to another company")
            mv.add_argument("id")
            mv.add_argument("--company", required=True)
            ops.add_parser("sync", help="register the COMPANIES/ and PROJECTS/ definition files")

    tc = sub.add_parser("task-add")
    tc.add_argument("title")
    tc.add_argument("--project", default="default")
    tc.add_argument("--priority", type=int, default=3)
    tc.add_argument("--impact", type=float, default=3)
    tc.add_argument("--cost", type=float, default=1)
    tc.add_argument("--risk", type=float, default=1)
    tc.add_argument("--model-class", default="B")
    tc.add_argument("--data-class", choices=["PUBLIC","INTERNAL","CONFIDENTIAL","SECRET"], default="INTERNAL")
    tc.add_argument("--success", default="", help="success criteria")
    tc.add_argument("--next", default="", help="next action")
    tc.add_argument("--depends", default="")

    tu = sub.add_parser("task-update")
    tu.add_argument("task_id")
    tu.add_argument("--status")
    tu.add_argument("--next")
    tu.add_argument("--owner")

    td = sub.add_parser("task-done")
    td.add_argument("task_id")
    td.add_argument("--evidence", required=True)
    td.add_argument("--next", default="")

    tf = sub.add_parser("task-fail")
    tf.add_argument("task_id")
    tf.add_argument("--error", required=True)

    ap = sub.add_parser("approval-add")
    ap.add_argument("action")
    for f in ("why", "cost", "max-downside", "expected-benefit", "reversibility",
              "prepared", "resumes", "owner-action", "task-id"):
        ap.add_argument(f"--{f}", default="")

    ad = sub.add_parser("approve")
    ad.add_argument("approval_id")
    dn = sub.add_parser("deny")
    dn.add_argument("approval_id")
    sub.add_parser("approvals", help="list pending approvals")

    ing = sub.add_parser("ingest", help="ingest an AI sync packet")
    ing.add_argument("path", nargs="?", help="packet file; omit to read stdin")
    sub.add_parser("ingest-inbox", help="process INBOX/pending")

    wa = sub.add_parser("whatsapp", help="route one owner message")
    wa.add_argument("message", nargs="+")
    wa.add_argument("--sender", default="owner")
    wa.add_argument("--channel", choices=["openclaw"], default=None,
                    help="bridge-originated message: validated, attributed, and logged")
    wa.add_argument("--principal", default=None, help="sender id (with --channel)")
    wa.add_argument("--key-id", default=None, help="enrolled key identity (with --channel)")

    hc = sub.add_parser("health")
    hc.add_argument("--deep", action="store_true")

    sv = sub.add_parser("supervisor", help="compact deterministic autonomy snapshot")
    sv.add_argument("--deep", action="store_true")
    sv.add_argument("--json", action="store_true", help="machine-readable output")

    ae = sub.add_parser("audit-export", help="export the events log as a hash-chained, tamper-evident file")
    ae.add_argument("--out", help="write JSON here instead of AION_HOME/state/AUDIT_EXPORT-<stamp>.json")
    av = sub.add_parser("audit-verify", help="verify a hash-chained audit export")
    av.add_argument("path", help="path to a JSON file produced by 'aion audit-export'")
    sub.add_parser("routing-report", help="deterministic SQL report over model_usage")

    lr = sub.add_parser("learnrepo-run", help="run due deterministic LearnRepo health jobs")
    lr.add_argument("--mode", choices=["nightly", "daily", "weekly", "monthly", "quarterly"], default="nightly")
    sub.add_parser("learnrepo-status", help="show LearnRepo queue/health state")

    vf = sub.add_parser("verify", help="is LucyOS sound on THIS machine, and what can it do")
    vf.add_argument("--deep", action="store_true", help="also run the full test suite here")
    vf.add_argument("--deploy-readiness", action="store_true",
                     help="also report exact-SHA deploy readiness (authority hash drift), "
                          "separate from runtime health")
    vf.add_argument("--json", action="store_true", help="machine-readable output")

    rt = sub.add_parser("route", help="decide which model class should do a task")
    rt.add_argument("kind")
    rt.add_argument("--complexity", type=int, default=2)
    rt.add_argument("--stakes", default="low")
    rt.add_argument("--ambiguity", default="low")

    us = sub.add_parser("usage", help="record model usage")
    us.add_argument("model")
    us.add_argument("model_class")
    us.add_argument("--in-tokens", type=int, default=0)
    us.add_argument("--out-tokens", type=int, default=0)
    us.add_argument("--cost", type=float, default=0.0)
    us.add_argument("--task-id")
    us.add_argument("--note", default="")

    mo = sub.add_parser("money-add", help="record money with an explicit reality stage")
    mo.add_argument("kind", choices=["revenue", "cost", "reserve"])
    mo.add_argument("amount", type=float)
    mo.add_argument("--stage", default="ACTUAL", choices=list(metrics.STAGES))
    mo.add_argument("--description", default="")
    mo.add_argument("--evidence", default="")
    mo.add_argument("--payer-id", help="stable payer identifier for repeat-payer measurement")
    mo.add_argument("--project", default="default")
    mo.add_argument("--delivery-id", help="explicit delivery attribution")
    mo.add_argument("--cost-category", choices=list(deliveries.COST_CATEGORIES))

    dl = sub.add_parser("delivery-add", help="record delivery evidence")
    dl.add_argument("--delivery-id", help="stable external id; generated when omitted")
    dl.add_argument("--project", default="default")
    dl.add_argument("--payer-id")
    dl.add_argument("--customer-id")
    dl.add_argument("--status", default="COMPLETED", choices=list(deliveries.STATUSES))
    dl.add_argument("--reference", default="")
    dl.add_argument("--evidence", default="")

    fa = sub.add_parser("finance-attribute", help="link an existing finance row to a delivery")
    fa.add_argument("finance_id", type=int)
    fa.add_argument("delivery_id")

    mc = sub.add_parser("month-close", help="attest a completed project month")
    mc.add_argument("project")
    mc.add_argument("month", help="completed calendar month, YYYY-MM")
    mc.add_argument("--costs-complete", action="store_true", required=True)
    mc.add_argument("--evidence", required=True)

    hd = sub.add_parser("hands-off-evaluate", help="derive a completed UTC operating day")
    hd.add_argument("--day", help="past UTC day YYYY-MM-DD; defaults to yesterday")

    rem = sub.add_parser("remember")
    rem.add_argument("kind", choices=list(memory.KINDS))
    rem.add_argument("title")
    rem.add_argument("body")
    rem.add_argument("--confidence", default="INFERENCE", choices=list(memory.CONFIDENCE))
    rem.add_argument("--source", default="")
    rem.add_argument("--project", default="default")

    se = sub.add_parser("search")
    se.add_argument("query", nargs="+")
    se.add_argument("--limit", type=int, default=10)
    where = se.add_mutually_exclusive_group()
    where.add_argument("--project", default="default")
    where.add_argument("--all", action="store_true", help="search every company (recorded)")

    de = sub.add_parser("decide")
    de.add_argument("subject")
    de.add_argument("decision")
    de.add_argument("--rationale", default="")
    de.add_argument("--evidence", default="")

    wy = sub.add_parser("why")
    wy.add_argument("ref_id")

    er = sub.add_parser("error-add")
    er.add_argument("component")
    er.add_argument("message")
    er.add_argument("--detail", default="")
    er.add_argument("--task-id")

    ere = sub.add_parser("error-resolve")
    ere.add_argument("error_id")
    ere.add_argument("--root-cause", required=True)
    ere.add_argument("--fix", required=True)
    ere.add_argument("--lesson", default="")

    ck = sub.add_parser("checkpoint")
    for f in ("objective", "current-state", "current-task", "last-verified-success",
              "last-failure", "bottleneck", "next-action", "files-to-read"):
        ck.add_argument(f"--{f}")

    sc = sub.add_parser("scan", help="scan a path for secrets before committing")
    sc.add_argument("path", nargs="?", default=".")

    sub.add_parser("drive-check", help="Drive list/read/write capability probe")

    sec = sub.add_parser("secrets")
    sec.add_argument("op", choices=["init", "set", "list"])
    sec.add_argument("name", nargs="?")

    nb = sub.add_parser("notebook", help="the hand-editable shared notebook")
    nb.add_argument("op", choices=["sync", "path", "recent"], nargs="?", default="sync")

    ss = sub.add_parser("session", help="per-session work log")
    ss.add_argument("op", choices=["start", "log", "end", "index", "open"])
    ss.add_argument("session_id", nargs="?")
    ss.add_argument("--text", default="", help="log entry text")
    ss.add_argument("--actor", default="openclaw")
    ss.add_argument("--model", default="")
    ss.add_argument("--model-class", default="B")
    ss.add_argument("--objective", default="")
    ss.add_argument("--kind", default="note")
    ss.add_argument("--outcome", default="")
    ss.add_argument("--resume-point", default="")
    ss.add_argument("--spend", type=float, default=0.0)

    pl = sub.add_parser("plan", help="apply, check or inspect a strong-model plan")
    pl.add_argument("op", choices=["apply", "check", "template", "status"])
    pl.add_argument("target", nargs="?", help="plan file, or plan id for status")

    wk = sub.add_parser("work", help="run the autonomous execution loop")
    wk.add_argument("--max", type=int, default=5)
    wk.add_argument("--dry-run", action="store_true")

    sk = sub.add_parser("skills", help="inspect, sync, or plan the LucyOS skill catalog")
    sk.add_argument("op", choices=["status", "sync", "list", "plan"], nargs="?", default="status")
    sk.add_argument("--target", choices=["current", "macos-arm64"], default="current")

    ar = sub.add_parser("architecture-check", help="deterministically audit a skill integration proposal")
    ar.add_argument("path", help="JSON proposal file")
    ar.add_argument("--record", action="store_true", help="record result as LearnRepo ARCHITECTURE evidence")

    sub.add_parser("capabilities", help="what this machine can execute right now")
    ms = sub.add_parser("milestones", help="measured progress toward the mission")
    ms.add_argument("--new", action="store_true",
                    help="print only major milestones reached since last check")
    sub.add_parser("governor", help="apply the budget policy to the queue now")
    hf = sub.add_parser("handoff", help="hand unattended work to the cheap worker")
    hf.add_argument("op", choices=["status", "now", "prompt"], nargs="?", default="status")

    ac = sub.add_parser("allow-command", help="allowlist a command prefix for the worker")
    ac.add_argument("prefix")

    cc = sub.add_parser("set-cloud-cmd", help="command template for the cheap cloud worker")
    cc.add_argument("template", help="must contain {prompt_file}")

    ctx = sub.add_parser("context", help="build a task-specific context packet")
    ctx.add_argument("task_id")
    ctx.add_argument("--module")
    ctx.add_argument("--budget-bytes", type=int)
    ctx.add_argument("--since")
    ctx.add_argument("--json", action="store_true")
    ctx.add_argument("--harness-role", choices=["deterministic", "cheap", "specialist", "reviewer"])
    ctx.add_argument("--slice", action="append", default=[], metavar="PATH:START:END")
    ctx.add_argument("--expected-sha")
    env = sub.add_parser("envelope-validate", help="validate one untrusted Lucy Envelope v1 without side effects")
    env.add_argument("file", help="JSON file; does not grant authority to mutate")
    env.add_argument("--allowed-path", action="append", default=[])
    arank = sub.add_parser("agent-rank", help="read-only AION registry reliability/cost candidates")
    arank.add_argument("capability")
    team = sub.add_parser("agent-team-plan", help="validate existing AION child task collaboration without claiming")
    team.add_argument("parent_task_id")
    team.add_argument("assignments_json")
    dispute = sub.add_parser("agent-dispute", help="evidence triage for untrusted multi-agent reviews")
    dispute.add_argument("proposal_json")
    dispute.add_argument("reviews_json")

    cctx = sub.add_parser("context-compile", help="build read-only derived local context")
    cctx.add_argument("--task", default=None)
    cctx.add_argument("--project", default=None)
    cctx.add_argument("--budget-bytes", type=int, default=28 * 1024)
    cctx.add_argument("--output-root", default=None)

    args = p.parse_args(argv)
    cmd = args.cmd

    # `verify` is the diagnostic of last resort: it must still run on a machine
    # whose shared brain or database is broken, which is exactly when
    # bootstrap.ensure() would raise.
    if cmd not in ("init", "verify"):
        bootstrap.ensure()

    # A misspelt project would escape its company's limits, so refuse it here.
    if cmd in ("task-add", "money-add", "delivery-add", "month-close", "remember", "search"):
        args.project = projects.require(args.project)

    if cmd == "init":
        n = bootstrap.ensure()
        reports.render_markdown_surfaces()
        owner_setup.write()
        _print(f"shared brain ready at {config.home()} ({n} paths created)")
    elif cmd == "boot":
        _print(resume.boot())
    elif cmd == "status":
        reports.render_markdown_surfaces()
        _print(reports.status())
    elif cmd == "today":
        _print(reports.today())
    elif cmd == "money":
        _print(reports.money())
    elif cmd == "blockers":
        _print(reports.blockers())
    elif cmd == "experiment-status":
        _print(experiments.report(args.experiment_id))
    elif cmd == "experiment-decide":
        _print(experiments.decide(args.experiment_id))
    elif cmd == "money-path":
        from . import money_path
        _print(money_path.report(args.project))
    elif cmd == "errors":
        _print(reports.error_list())
    elif cmd == "agents":
        _print(reports.agent_list())
    elif cmd == "report":
        _print(reports.full_report())
    elif cmd == "sync-docs":
        _print("\n".join(reports.render_markdown_surfaces()))
    elif cmd == "owner-setup":
        _print(owner_setup.write(probe_external=True))
    elif cmd == "fable-pack":
        _print("\n".join(fable.build_pack()))
    elif cmd == "fable-ready":
        _print(fable.readiness_report())
    elif cmd == "fable-phase":
        _print(fable.set_phase(args.phase) if args.phase else fable.budget())
    elif cmd == "seed":
        result = seed.apply()
        if result["skipped"]:
            _print("already seeded — nothing changed")
        else:
            reports.render_markdown_surfaces()
            _print(f"seeded {result['decisions']} decisions and "
                   f"{len(result['tasks'])} opening tasks")
    elif cmd == "backup":
        if not args.verify_only:
            _print(f"created {backup.create()}")
        result = backup.verify()
        _print(result["detail"])
        return 0 if result["ok"] else 1
    elif cmd == "secrets-backup":
        try:
            passphrase = backup.escrow_passphrase()
            if not args.verify_only:
                _print(f"created {backup.secrets_backup(passphrase)}")
        except backup.BackupError as exc:
            _print(str(exc))
            return 1
        result = backup.secrets_verify(passphrase)
        _print(result["detail"])
        return 0 if result["ok"] else 1
    elif cmd == "sevaa-reconcile":
        from . import sevaa
        if not sevaa.automation_token():
            _print(f"not configured: {sevaa.AUTOMATION_TOKEN_NAME} has no secret store value")
            return 0
        result = sevaa.reconcile_payments()
        if result["ok"]:
            _print(f"{len(result['recorded'])} payment(s) recorded")
        else:
            _print(f"skipped: {result['error']}")
        return 0 if result["ok"] else 1
    elif cmd == "openclaw-check":
        from bridges import openclaw_check
        _print(openclaw_check.check())
    elif cmd == "export":
        from . import portability
        path = portability.export()
        _print(f"exported {path}")
    elif cmd == "import":
        from . import portability
        try:
            result = portability.import_(Path(args.archive))
        except portability.PortabilityError as exc:
            _print(str(exc))
            return 1
        _print(result)
    elif cmd == "tasks":
        scope = None
        if args.project:
            scope = {projects.require(args.project).lower()}
        elif args.company:
            projects.company(args.company)
            scope = {r["project_id"].lower() for r in projects.in_company(args.company)}
        _print(reports.task_list(args.limit, scope))
    elif cmd in ("company", "project"):
        _print(_company_command(args))
    elif cmd == "task-add":
        _print(tasks.create(args.title, project=args.project, priority=args.priority,
                            impact=args.impact, cost=args.cost, risk=args.risk,
                            model_class=args.model_class, data_class=args.data_class, success_criteria=args.success,
                            next_action=args.next, dependencies=args.depends))
    elif cmd == "task-update":
        kw = {k: v for k, v in (("status", args.status), ("next_action", args.next),
                                ("owner_agent", args.owner)) if v}
        if kw.get("status") == "READY":
            tasks.requeue(args.task_id, **{k: v for k, v in kw.items() if k != "status"})
        else:
            tasks.update(args.task_id, **kw)
        _print(dict(tasks.get(args.task_id)))
    elif cmd == "task-done":
        tasks.complete(args.task_id, args.evidence, args.next)
        _print(f"{args.task_id} DONE with evidence recorded")
    elif cmd == "task-fail":
        _print(f"{args.task_id} -> {tasks.fail(args.task_id, args.error)}")
    elif cmd == "approval-add":
        held = tasks.get(args.task_id) if args.task_id else None
        aid = approvals.create(
            args.action, project=held["project"] if held else "default", why=args.why, cost=args.cost or "none",
            max_downside=args.max_downside, expected_benefit=args.expected_benefit,
            reversibility=args.reversibility or "unknown", prepared=args.prepared,
            resumes=args.resumes, owner_action=args.owner_action,
            task_id=args.task_id or None)
        reports.render_markdown_surfaces()
        _print(approvals.render(approvals.get(aid)))
    elif cmd in ("approve", "deny"):
        _print(router.handle(f"{cmd} {args.approval_id}", sender="owner-cli"))
    elif cmd == "approvals":
        rows = approvals.pending()
        _print("\n\n".join(approvals.render(r) for r in rows) or "no pending approvals")
    elif cmd == "ingest":
        text = Path(args.path).read_text(encoding="utf-8") if args.path else sys.stdin.read()
        _print(packets.ingest(text, source_path=Path(args.path) if args.path else None))
    elif cmd == "ingest-inbox":
        _print(packets.ingest_inbox())
    elif cmd == "whatsapp":
        if args.channel or args.principal or args.key_id:
            _print(_bridge_whatsapp(args))
        else:
            _print(router.handle(" ".join(args.message), sender=args.sender))
    elif cmd == "health":
        r = health.run_all(deep=args.deep)
        for c in r["checks"]:
            mark = "OK  " if c["ok"] else ("WARN" if not c.get("required", True) else "FAIL")
            print(f"{mark} {c['name']}: {c['detail']}")
        advisory = [n for n in r["failing"] if n not in r["required_failing"]]
        if r["healthy"]:
            msg = "healthy"
            if advisory:
                msg += " (advisory: " + ", ".join(advisory) + ")"
            print(msg)
        else:
            print("FAILING: " + ", ".join(r["required_failing"]))
        return 0 if r["healthy"] else 1
    elif cmd == "supervisor":
        snap = health.supervisor_snapshot(deep=args.deep)
        _print(snap if args.json else health.render_supervisor(snap))
    elif cmd == "audit-export":
        chain = reports.audit_export()
        out = Path(args.out) if args.out else (
            config.home() / "state" / f"AUDIT_EXPORT-{util.now().replace(':', '').replace('-', '')}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(chain, indent=2))
        _print(f"exported {len(chain)} record(s) to {out}")
    elif cmd == "audit-verify":
        chain = json.loads(Path(args.path).read_text())
        result = reports.audit_verify(chain)
        _print(result)
        return 0 if result["ok"] else 1
    elif cmd == "routing-report":
        _print(reports.routing_report())
    elif cmd == "learnrepo-run":
        _print(learnrepo.run_due(mode=args.mode))
    elif cmd == "learnrepo-status":
        _print(learnrepo.status())
    elif cmd == "verify":
        result = health.verify(deep=args.deep, deploy_readiness_check=args.deploy_readiness)
        _print(result if args.json else health.render_verify(result))
        return result["exit_code"]
    elif cmd == "route":
        _print(agents.route(args.kind, args.complexity, args.stakes, args.ambiguity))
    elif cmd == "usage":
        metrics.record_usage(args.model, args.model_class, input_tokens=args.in_tokens,
                             output_tokens=args.out_tokens, cost_inr=args.cost,
                             task_id=args.task_id, note=args.note)
        _print(metrics.budget_status())
    elif cmd == "money-add":
        metrics.record_money(args.kind, args.amount, stage=args.stage,
                             project=args.project,
                             description=args.description, evidence=args.evidence,
                             payer_id=args.payer_id, delivery_id=args.delivery_id,
                             cost_category=args.cost_category)
        _print(reports.money())
    elif cmd == "delivery-add":
        _print(deliveries.record(
            delivery_id=args.delivery_id, project=args.project, payer_id=args.payer_id,
            customer_id=args.customer_id, status=args.status, reference=args.reference,
            evidence=args.evidence))
    elif cmd == "finance-attribute":
        deliveries.attribute_finance(args.finance_id, args.delivery_id)
        _print(f"finance row {args.finance_id} attributed to {args.delivery_id}")
    elif cmd == "month-close":
        deliveries.close_month(args.project, args.month,
                               costs_complete=args.costs_complete, evidence=args.evidence)
        _print(f"closed {args.project} {args.month} with complete attributable costs")
    elif cmd == "hands-off-evaluate":
        _print(autonomy.evaluate_day(args.day) if args.day else autonomy.evaluate_yesterday())
    elif cmd == "remember":
        _print(memory.remember(args.kind, args.title, args.body, confidence=args.confidence,
                               project=args.project, source=args.source))
    elif cmd == "search":
        rows = memory.search(" ".join(args.query), limit=args.limit,
                             project=None if args.all else args.project)
        _print("\n".join(f"{r['memory_id']} [{r['kind']}/{r['confidence']}] {r['title']}"
                         for r in rows) or "no matches")
    elif cmd == "decide":
        _print(memory.decide(args.subject, args.decision, args.rationale, args.evidence))
    elif cmd == "why":
        _print(memory.why(args.ref_id))
    elif cmd == "error-add":
        _print(errors.record(args.component, args.message, args.detail, args.task_id))
    elif cmd == "error-resolve":
        errors.resolve(args.error_id, args.root_cause, args.fix, args.lesson)
        _print(f"{args.error_id} resolved")
    elif cmd == "checkpoint":
        _print(resume.checkpoint(**{
            k: getattr(args, k) for k in
            ("objective", "current_state", "current_task", "last_verified_success",
             "last_failure", "bottleneck", "next_action", "files_to_read")
            if getattr(args, k, None)}))
    elif cmd == "scan":
        found = security.scan_paths(Path(args.path))
        if not found:
            _print("clean: no credential-shaped content found")
            return 0
        for f in found:
            print(f"{f['file']}:{f['line']} {f['kind']} {f['preview']}")
        return 1
    elif cmd == "drive-check":
        from bridges.drive_bridge import capability
        cap = capability()
        if cap["detail"] == "rclone not installed":
            _print("rclone not installed")
            return 0
        _print(cap)
    elif cmd == "secrets":
        if args.op == "init":
            _print(str(bootstrap.init_secret_store()))
        elif args.op == "set":
            if not args.name:
                print("usage: aion secrets set <NAME>", file=sys.stderr)
                return 2
            value = getpass.getpass(f"value for {args.name} (hidden, stays on this machine): ")
            bootstrap.set_secret(args.name, value)
            _print(f"{args.name} stored in {config.secrets_file()} (0600). Value not logged.")
        else:
            sf = config.secrets_file()
            names = [l.split("=", 1)[0] for l in sf.read_text().splitlines()
                     if l.strip() and not l.startswith("#")] if sf.exists() else []
            _print("\n".join(names) or "no secrets stored")
    elif cmd == "notebook":
        if args.op == "path":
            _print(str(notebook.ensure()))
        elif args.op == "recent":
            _print("\n".join(f"{r['entry_id']} [{r['kind']}] {r['title']} "
                             f"(by {r['author']} -> {r['created_ref']})"
                             for r in notebook.recent()) or "notebook is empty")
        else:
            _print(notebook.sync())
    elif cmd == "session":
        if args.op == "start":
            _print(sessions.start(args.actor, model=args.model, model_class=args.model_class,
                                  objective=args.objective))
        elif args.op == "log":
            if not args.session_id or not args.text:
                print("usage: aion session log <SESSION_ID> --text '...' [--kind KIND]",
                      file=sys.stderr)
                return 2
            sessions.log(args.session_id, args.kind, args.text)
            _print("logged")
        elif args.op == "end":
            if not args.session_id:
                print("usage: aion session end <SESSION_ID> --outcome '...'", file=sys.stderr)
                return 2
            _print(sessions.end(args.session_id, outcome=args.outcome,
                                resume_point=args.resume_point, spend_inr=args.spend))
        elif args.op == "open":
            _print("\n".join(f"{r['session_id']} {r['actor']} since {r['started_at']}"
                             for r in sessions.open_sessions()) or "no open sessions")
        else:
            _print("\n".join(f"{r['session_id']} {r['actor']:9} {r['started_at'][:16]} "
                             f"{r['status']:7} INR{r['spend_inr']:>6} {(r['outcome'] or '')[:60]}"
                             for r in sessions.index()) or "no sessions recorded")
    elif cmd == "plan":
        if args.op == "template":
            _print(str(plan.write_schema()))
        elif args.op == "status":
            if not args.target:
                raise CliError("usage: aion plan status <PLAN_ID>")
            _print(plan.status(args.target))
        else:
            if not args.target:
                raise CliError(f"usage: aion plan {args.op} <file.json>")
            doc = plan.load(Path(args.target))
            problems = plan.validate(doc)
            if projects.find(doc.get("project", "default")) is None:
                problems.append(f"project {doc.get('project')!r} is not registered; "
                                "create it with `aion project create`")
            if args.op == "check":
                _print("plan is executable" if not problems
                       else "problems:\n  - " + "\n  - ".join(problems))
                return 0 if not problems else 1
            if problems:
                raise CliError("plan rejected:\n  - " + "\n  - ".join(problems))
            result = plan.apply(doc, source=str(args.target))
            reports.render_markdown_surfaces()
            _print(result)
    elif cmd == "work":
        result = worker.work(max_tasks=args.max, dry_run=args.dry_run)
        _print(result)
    elif cmd == "governor":
        _print(governor.enforce())
    elif cmd == "handoff":
        if args.op == "now":
            _print(handoff.execute("requested by the owner"))
        elif args.op == "prompt":
            _print(handoff.build_prompt().read_text())
        else:
            _print(handoff.status())
    elif cmd == "milestones":
        if args.new:
            fresh = [c for c in milestones.newly_reached() if c in milestones.MAJOR]
            _print(" ".join(fresh) if fresh else "none")
        else:
            _print(milestones.report())
    elif cmd == "skills":
        from . import skills
        if args.op == "sync":
            _print(skills.sync_catalog())
        elif args.op == "list":
            _print([dict(r) for r in skills.all_skills()])
        elif args.op == "plan":
            from . import platform_resolver
            profile = ({"os": "macos", "arch": "arm64", "ram_gb": None, "apple_silicon": True}
                       if args.target == "macos-arm64" else platform_resolver.machine_profile())
            _print(platform_resolver.resolve(profile=profile))
        else:
            rows = skills.all_skills()
            from collections import Counter
            _print({"registered": len(rows),
                    "enabled": sum(bool(r["enabled"]) for r in rows),
                    "lifecycle": dict(Counter(r["lifecycle_state"] for r in rows)),
                    "catalog_manifests": len(skills.catalog_manifests()),
                    "catalog_errors": skills.validate_catalog()})
    elif cmd == "architecture-check":
        from . import architecture
        proposal = architecture.load_proposal(args.path)
        _print(architecture.audit_and_record(proposal) if args.record else architecture.audit(proposal))
    elif cmd == "capabilities":
        _print(worker.capability_report())
    elif cmd == "allow-command":
        worker.allow_command(args.prefix)
        _print(f"allowlisted: {args.prefix!r}")
    elif cmd == "set-cloud-cmd":
        if "{prompt_file}" not in args.template:
            raise CliError("the template must contain {prompt_file}")
        db.set_meta("cloud_worker_cmd", args.template)
        _print(f"cloud worker: {args.template}")
    elif cmd == "context":
        from . import context
        try:
            if args.harness_role:
                if args.module or args.since:
                    raise ValueError("--harness-role cannot combine with --module or --since")
                slices = []
                for item in args.slice:
                    path, start, end = item.rsplit(":", 2)
                    slices.append((path, int(start), int(end)))
                _print(context.compile_agent_packet(
                    args.task_id, role=args.harness_role, slices=slices,
                    budget_bytes=args.budget_bytes or 8192, expected_sha=args.expected_sha))
            else:
                if args.slice or args.expected_sha:
                    raise ValueError("--slice and --expected-sha require --harness-role")
                _print(context.build(args.task_id, module=args.module, budget_bytes=args.budget_bytes,
                                     since=args.since, json_output=args.json))
        except (ValueError, OSError) as exc:
            raise CliError(security.redact(str(exc))) from None
    elif cmd == "envelope-validate":
        from . import packets
        try:
            data = json.loads(Path(args.file).read_text(encoding="utf-8"))
            packets.validate_agent_envelope(data, allowed_paths=args.allowed_path)
            _print({"status": "VALID", "authorized_mutation": False})
        except (ValueError, OSError, packets.PacketError) as exc:
            raise CliError(security.redact(str(exc))) from None
    elif cmd in ("agent-rank", "agent-team-plan", "agent-dispute"):
        from . import packets
        try:
            if cmd == "agent-rank":
                _print(packets.rank_agent_candidates(args.capability))
            elif cmd == "agent-team-plan":
                body = json.loads(Path(args.assignments_json).read_text(encoding="utf-8"))
                _print(packets.propose_agent_collaboration(args.parent_task_id, body))
            else:
                proposal = json.loads(Path(args.proposal_json).read_text(encoding="utf-8"))
                reviews = json.loads(Path(args.reviews_json).read_text(encoding="utf-8"))
                _print(packets.adjudicate_agent_reviews(proposal, reviews))
        except (ValueError, OSError, packets.PacketError) as exc:
            raise CliError(security.redact(str(exc))) from None
    elif cmd == "context-compile":
        from .recall import context_compiler
        _print(context_compiler.compile_context(
            repo=Path(__file__).resolve().parents[1], task_id=args.task,
            project=args.project,
            output_root=Path(args.output_root) if args.output_root else None,
            budget_bytes=args.budget_bytes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
