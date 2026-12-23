"""Company and project separation (TR-5-02): one company never reaches another."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.base import AionTest
from aion_core import (api, approvals, cli, config, context, db, errors, memory, metrics, packets,
                       plan, projects, tasks, worker)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue() + err.getvalue()


class TwoCompanies(AionTest):
    def setUp(self):
        super().setUp()
        for name in ("acme", "zenith"):
            projects.create_company(name)
            projects.create_project(f"{name}-site", name)
        patcher = mock.patch("aion_core.worker.ollama_available", return_value=False)
        self.ollama = patcher.start()
        self.addCleanup(patcher.stop)
        db.set_meta("cloud_worker_cmd", "echo {prompt_file}")

    def model_task(self, project="acme-site", **kw):
        kw.setdefault("model_class", "B")
        return tasks.create("draft a note", project=project, **kw)

    def work(self):
        with mock.patch("aion_core.worker.run_cloud",
                        return_value={"ok": True, "output": "text"}) as cloud:
            worker.work(10)
        return cloud

    def status(self, task_id):
        return tasks.get(task_id)["status"]


class UpgradeTest(AionTest):
    def test_a_v12_database_upgrades_itself_and_keeps_every_row(self):
        a = tasks.create("old work", project="Old Client")
        aid = approvals.create("pay", task_id=a)  # filed under 'default' before v13
        metrics.record_money("revenue", 5, project="other", evidence="x")
        conn = db.connect()
        conn.executescript("DROP TABLE projects; DROP TABLE workspaces;"
                           "UPDATE meta SET value='12' WHERE key='schema_version';")
        db.close()

        self.assertEqual(db.get_meta("schema_version"), str(config.SCHEMA_VERSION))
        self.assertEqual([c["workspace_id"] for c in projects.companies()], ["personal"])
        self.assertEqual({p["project_id"] for p in projects.in_company("personal")},
                         {"default", "lucyos", "Old Client", "other"})
        self.assertEqual(tasks.get(a)["title"], "old work")
        self.assertEqual(approvals.get(aid)["project"], "Old Client")

    def test_reopening_does_not_bring_back_or_reset_anything(self):
        projects.create_company("acme")
        projects.create_project("site", "acme")
        tasks.create("stray", project="unknown-name")
        db.close()
        self.assertIsNone(projects.find("unknown-name"))
        self.assertEqual(projects.find("site")["workspace_id"], "acme")


class RecordsTest(TwoCompanies):
    def test_ids_are_checked_and_never_reused_in_another_case(self):
        for bad in ("", "Acme", "a b", "../x", "x" * 49):
            with self.assertRaises(ValueError):
                projects.create_company(bad)
        db.connect().execute("INSERT INTO projects VALUES('Legacy','personal','L','','ACTIVE','{}','','t','t')")
        with self.assertRaises(ValueError):
            projects.create_project("legacy", "acme")

    def test_lucyos_own_records_cannot_be_moved_into_a_company(self):
        for ref in ("default", "lucyos"):
            with self.assertRaises(ValueError):
                projects.move_project(ref, "acme")

    def test_a_misspelt_limit_is_refused(self):
        for bad in ({"montly_cap_inr": 5}, {"daily_cap_inr": -1}, {"daily_cap_inr": float("nan")},
                    {"daily_cap_inr": True}, {"max_model_class": "Z"},
                    {"allowed_executors": ["clod"]}, {"approval_required_kinds": "spend"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                projects.set_limits("workspaces", "acme", bad)
        self.assertEqual(json.loads(projects.company("acme")["policy_json"]), {})

    def test_rename_keeps_the_id(self):
        projects.rename("workspaces", "acme", "Acme Ltd")
        self.assertEqual(projects.company("acme")["name"], "Acme Ltd")

    def test_each_company_sees_only_its_own_money(self):
        metrics.record_money("revenue", 100, project="acme-site", evidence="inv")
        metrics.record_money("revenue", 7, project="zenith-site", evidence="inv")
        metrics.record_money("revenue", 9999, project="acme-site", stage="FORECAST")
        self.assertEqual(projects.money("acme")["revenue_inr"], 100)
        self.assertEqual(projects.money("zenith")["revenue_inr"], 7)

    def test_api_lists_company_and_flags_unregistered_names(self):
        tasks.create("stray", project="typo")
        rows = {r["project"]: r for r in api.projects()}
        self.assertEqual(rows["acme-site"]["company"], "acme")
        self.assertIsNone(rows["typo"]["company"])


class ContextSeparationTest(TwoCompanies):
    MARKER = "Zenith margin is forty percent"

    def test_nothing_from_one_company_reaches_another_companys_prompt(self):
        from aion_core import resume
        z = tasks.create("draft a note for the client", project="zenith-site")
        memory.remember("fact", "draft a note", self.MARKER, project="zenith-site")
        approvals.create(self.MARKER, project="zenith-site", task_id=z)
        errors.record("worker", self.MARKER, task_id=z)
        resume.checkpoint(current_state=self.MARKER, bottleneck=self.MARKER)
        a = self.model_task()
        prompt = worker._worker_prompt(tasks.get(a), worker.prepare_task_context(tasks.get(a)))
        self.assertNotIn("forty percent", prompt)
        self.assertNotIn("MEM-", prompt)

    def test_an_error_stays_with_its_own_company(self):
        a = self.model_task()
        errors.record("worker", "crane was late", task_id=a)
        other = self.model_task("acme-site")
        self.assertIn("crane was late", worker.prepare_task_context(tasks.get(other))["markdown"])

    def test_search_is_scoped_and_crossing_companies_is_recorded(self):
        memory.remember("fact", "rate card", "alpha", project="acme-site")
        memory.remember("fact", "rate card", "beta", project="zenith-site")
        for fts in (True, False):
            with mock.patch.object(db, "HAS_FTS", fts):
                self.assertEqual([r["body"] for r in memory.search("rate card", project="acme-site")],
                                 ["alpha"])
                self.assertEqual(memory.search("rate card"), [])
                self.assertEqual(len(memory.search("rate card", project=None)), 2)
        n = db.connect().execute(
            "SELECT COUNT(*) FROM events WHERE kind='memory.search_all'").fetchone()[0]
        self.assertEqual(n, 2)

    def test_the_same_sentence_is_kept_for_each_company(self):
        one = memory.remember("fact", "GST", "18%", project="acme-site")
        two = memory.remember("fact", "GST", "18%", project="zenith-site")
        self.assertNotEqual(one, two)
        self.assertEqual(memory.remember("fact", "GST", "18%", project="acme-site"), one)

    def test_plan_lesson_and_packet_conflict_stay_in_scope(self):
        step = {"id": "s", "title": "t", "kind": "test_run", "model_class": "DET",
                "exec_command": "echo hi", "success_criteria": "x"}
        doc = dict(plan.TEMPLATE, plan_id="P1", project="zenith-site",
                   objective="open Pune studio", steps=[step])
        plan.apply(doc)
        err = errors.record("worker", "boom", task_id=self.model_task("zenith-site"))
        errors.resolve(err, "r", "f", "Pune studio lesson")
        self.assertEqual(memory.search("Pune studio"), [])
        self.assertEqual(len(memory.search("Pune studio", project="zenith-site")), 2)
        memory.remember("fact", "Budget: 5", "Budget: 5", project="zenith-site")
        self.assertEqual(packets._detect_conflicts({"VERIFIED FACTS": "Budget: 9"}, "acme-site"), [])
        self.assertEqual(len(packets._detect_conflicts({"VERIFIED FACTS": "Budget: 9"}, "zenith-site")), 1)

    def test_worker_approvals_are_filed_under_the_tasks_project(self):
        owner = tasks.create("sign", project="acme-site", model_class="D")
        refused = tasks.create("probe", project="acme-site", model_class="DET", exec_command="uname -a")
        self.work()
        for t in (owner, refused):
            self.assertEqual(approvals.get(tasks.get(t)["approval_id"])["project"], "acme-site")


class LimitsTest(TwoCompanies):
    def spend(self, project, amount):
        t = tasks.create("paid", project=project, status="WAITING")
        metrics.record_usage("m", "B", cost_inr=amount, task_id=t)

    def assertHeldThenReleased(self, task_id, lift):
        self.assertEqual(self.work().call_count, 0)
        self.assertEqual(self.status(task_id), "WAITING")
        self.assertTrue(tasks.get(task_id)["blockers"].startswith(projects.HOLD))
        lift()
        self.assertEqual(self.work().call_count, 1)
        self.assertNotEqual(self.status(task_id), "WAITING")

    def test_one_companys_cap_holds_only_that_company(self):
        projects.set_limits("workspaces", "acme", {"daily_cap_inr": 50})
        self.spend("acme-site", 50)
        a, z = self.model_task(), self.model_task("zenith-site")
        free = tasks.create("echo", project="acme-site", model_class="DET", exec_command="echo hi")
        self.assertEqual(self.work().call_count, 1)
        self.assertEqual([self.status(t) for t in (a, z, free)], ["WAITING", "NEEDS_REVIEW", "DONE"])
        projects.set_limits("workspaces", "acme", {"daily_cap_inr": None})
        self.work()
        self.assertEqual(self.status(a), "NEEDS_REVIEW")

    def test_a_project_cannot_outspend_its_company(self):
        projects.create_project("acme-two", "acme")
        projects.set_limits("workspaces", "acme", {"monthly_cap_inr": 10})
        projects.set_limits("projects", "acme-two", {"monthly_cap_inr": 1000})
        self.spend("acme-site", 10)
        t = self.model_task("acme-two")
        self.work()
        self.assertEqual(self.status(t), "WAITING")

    def test_zero_cap_means_no_paid_work_but_local_model_still_runs(self):
        projects.set_limits("projects", "acme-site", {"daily_cap_inr": 0})
        a = self.model_task(model_class="A")
        self.work()
        self.assertEqual(self.status(a), "WAITING")
        self.ollama.return_value = True
        with mock.patch("aion_core.worker.run_ollama",
                        return_value={"ok": True, "output": "x", "model": "m"}):
            self.assertEqual(self.work().call_count, 0)
        self.assertEqual(self.status(a), "NEEDS_REVIEW")

    def test_model_class_limit(self):
        projects.set_limits("workspaces", "acme", {"max_model_class": "A"})
        self.assertHeldThenReleased(self.model_task(), lambda: projects.set_limits(
            "workspaces", "acme", {"max_model_class": "B"}))

    def test_data_class_limit(self):
        projects.set_limits("workspaces", "acme", {"data_class_ceiling": "PUBLIC"})
        self.assertHeldThenReleased(self.model_task(), lambda: projects.set_limits(
            "workspaces", "acme", {"data_class_ceiling": "INTERNAL"}))

    def test_executor_limit_is_the_overlap_of_company_and_project(self):
        projects.set_limits("workspaces", "acme", {"allowed_executors": ["ollama", "DET"]})
        projects.set_limits("projects", "acme-site", {"allowed_executors": ["cloud", "DET"]})
        self.assertHeldThenReleased(self.model_task(), lambda: projects.set_limits(
            "workspaces", "acme", {"allowed_executors": None}))

    def test_a_failed_free_provider_never_falls_back_to_a_forbidden_cloud(self):
        projects.set_limits("workspaces", "acme", {"allowed_executors": ["auxiliary"]})
        t = self.model_task(data_class="PUBLIC", validation_command="test -d .")
        with mock.patch("aion_core.model_gateway.complete", return_value={"ok": False}):
            self.assertEqual(self.work().call_count, 0)
        self.assertEqual(self.status(t), "WAITING")

    def test_paused_company_holds_its_work_only(self):
        projects.set_status("workspaces", "acme", "PAUSED")
        z = self.model_task("zenith-site")
        self.assertEqual(self.work().call_count, 1)
        self.assertNotEqual(self.status(z), "WAITING")
        self.assertHeldThenReleased(self.model_task(), lambda: projects.set_status(
            "workspaces", "acme", "ACTIVE"))

    def test_unregistered_project_is_held_until_registered(self):
        self.assertHeldThenReleased(
            self.model_task("acme-new"), lambda: projects.create_project("acme-new", "acme"))

    def test_a_kind_that_needs_the_owner_waits_for_approval_then_runs(self):
        projects.set_limits("workspaces", "acme", {"approval_required_kinds": ["real_money"]})
        t = self.model_task(kind="real_money")
        self.assertEqual(self.work().call_count, 0)
        aid = tasks.get(t)["approval_id"]
        self.assertEqual(self.status(t), "NEEDS_APPROVAL")
        approvals.decide(aid, "APPROVED")
        self.assertEqual(self.work().call_count, 1)

    def test_dry_run_says_why_it_would_be_held(self):
        projects.set_status("projects", "acme-site", "PAUSED")
        t = self.model_task()
        shown = {r["task_id"]: r["would"] for r in worker.work(5, dry_run=True)["results"]}
        self.assertIn("paused", shown[t])
        self.assertEqual(self.status(t), "READY")


class HandoffFeedTest(TwoCompanies):
    def test_the_http_task_feed_respects_company_limits(self):
        from bridges import http_server
        projects.set_status("workspaces", "acme", "PAUSED")
        projects.set_limits("workspaces", "zenith", {"approval_required_kinds": ["real_money"]})
        self.model_task(impact=5)
        self.model_task("zenith-site", impact=5, kind="real_money")
        self.model_task("nobody-registered-this", impact=5)
        self.assertIsNone(http_server._claim_scs_task())
        allowed = self.model_task("zenith-site", impact=1)
        self.assertEqual(http_server._claim_scs_task()["task_id"], allowed)


class QueuedStepTest(TwoCompanies):
    def test_a_queued_step_cannot_use_owner_commands(self):
        for cmd in ("aion company limits acme daily_cap_inr=", "./aion approve A-101",
                    "aion project show zenith-site", "python3 aion approve A-101",
                    "python3 -m aion_core.cli approve A-101", "aion allow-command ssh",
                    "aion whatsapp approve A-101", "bash scripts/lucyosctl whatsapp approve A-101"):
            with self.assertRaises(worker.Refused, msg=cmd):
                worker.check_command(cmd)
        worker.check_command("aion health")
        worker.check_command("grep approve docs/x.md")


class SyncTest(AionTest):
    def write(self, root, path, doc):
        p = Path(root) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc))

    def test_repository_definitions_sync_once_and_then_change_nothing(self):
        self.assertIn("strategy-factory", projects.sync()["added"])
        projects.set_status("projects", "strategy-factory", "PAUSED")
        again = projects.sync()
        self.assertEqual((again["added"], again["changed"]), ([], []))
        self.assertEqual(projects.find("strategy-factory")["status"], "PAUSED")
        self.assertEqual(json.loads(projects.find("strategy-factory")["policy_json"])
                         ["allowed_executors"], ["DET", "ollama", "cloud"])
        with self.assertRaises(ValueError):
            projects.set_limits("projects", "strategy-factory", {"daily_cap_inr": 1})

    def test_one_bad_file_changes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            self.write(root, "COMPANIES/acme/workspace.json", {"workspace_id": "acme"})
            self.write(root, "PROJECTS/site/project.json",
                       {"project_id": "site", "workspace_id": "acme", "policy": {"daily_cp": 1}})
            with self.assertRaises(ValueError):
                projects.sync(Path(root))
        self.assertEqual([c["workspace_id"] for c in projects.companies()], ["personal"])

    def test_a_file_cannot_replace_limits_set_here(self):
        projects.create_company("acme")
        projects.set_limits("workspaces", "acme", {"daily_cap_inr": 1})
        with tempfile.TemporaryDirectory() as root:
            self.write(root, "COMPANIES/acme/workspace.json", {"workspace_id": "acme"})
            with self.assertRaises(ValueError):
                projects.sync(Path(root))
        self.assertIn("daily_cap_inr", projects.company("acme")["policy_json"])


class CliTest(AionTest):
    def test_owner_flow(self):
        self.assertEqual(run_cli("company", "create", "acme", "--name", "Acme")[0], 0)
        self.assertEqual(run_cli("project", "create", "site", "--company", "acme")[0], 0)
        code, text = run_cli("company", "limits", "acme", "daily_cap_inr=100",
                             "allowed_executors=ollama,DET")
        self.assertEqual(code, 0, text)
        self.assertIn("daily_cap_inr: 100", text)
        self.assertNotIn("daily_cap_inr", run_cli("company", "limits", "acme", "daily_cap_inr=")[1])
        run_cli("task-add", "site work", "--project", "SITE")
        run_cli("task-add", "home work")
        self.assertIn("site work", run_cli("tasks", "--company", "acme")[1])
        self.assertNotIn("home work", run_cli("tasks", "--company", "acme")[1])
        run_cli("remember", "fact", "crane", "tall", "--project", "site")
        self.assertIn("no matches", run_cli("search", "crane")[1])
        self.assertIn("crane", run_cli("search", "crane", "--project", "site")[1])
        self.assertIn("crane", run_cli("search", "crane", "--all")[1])
        self.assertIn("site", run_cli("project", "list")[1])

    def test_a_misspelt_project_is_refused_before_anything_is_stored(self):
        for argv in (("task-add", "x", "--project", "sitte"),
                     ("money-add", "cost", "5", "--project", "sitte", "--evidence", "e"),
                     ("remember", "fact", "a", "b", "--project", "sitte"),
                     ("search", "a", "--project", "sitte")):
            code, text = run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("aion project create", text)
        self.assertEqual(tasks.counts(), {})


if __name__ == "__main__":
    unittest.main()
