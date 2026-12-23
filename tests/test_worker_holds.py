"""Holds and approvals in the work loop must end, not repeat or strand work."""
import unittest
from unittest import mock

from tests.base import AionTest
from aion_core import approvals, db, metrics, router, tasks, worker


class ApprovedWorkTest(AionTest):
    def test_an_approved_owner_step_does_not_starve_the_queue(self):
        owner = tasks.create("sign the lease", model_class="D", impact=5)
        worker.work(5)
        router.handle(f"APPROVE {tasks.get(owner)['approval_id']}")
        other = tasks.create("echo", model_class="DET", exec_command="echo hi", impact=1)
        worker.work(5)
        self.assertEqual(tasks.get(other)["status"], "DONE")
        self.assertEqual(tasks.get(owner)["status"], "WAITING")
        tasks.complete(owner, "signed copy filed")
        self.assertEqual(tasks.get(owner)["status"], "DONE")

    def test_approving_a_refused_command_asks_once_and_never_runs_it(self):
        t = tasks.create("probe", model_class="DET", exec_command="uname -a")
        worker.work(1)
        router.handle(f"APPROVE {tasks.get(t)['approval_id']}")
        result = worker.work(5)
        self.assertEqual([r["status"] for r in result["results"]], ["BLOCKED"])
        self.assertEqual(approvals.pending(), [])
        self.assertIn("allow-command", tasks.get(t)["next_action"])
        worker.allow_command("uname")
        tasks.requeue(t)
        worker.work(1)
        self.assertEqual(tasks.get(t)["status"], "DONE")

    def test_a_changed_command_needs_a_new_approval(self):
        t = tasks.create("probe", model_class="DET", exec_command="uname -a")
        worker.work(1)
        first = tasks.get(t)["approval_id"]
        router.handle(f"APPROVE {first}")
        tasks.update(t, exec_command="hostname")
        worker.work(1)
        self.assertEqual(tasks.get(t)["status"], "NEEDS_APPROVAL")
        self.assertNotEqual(tasks.get(t)["approval_id"], first)


class LiftedHoldTest(AionTest):
    def setUp(self):
        super().setUp()
        for name, value in (("ollama_available", False), ("cloud_command", "")):
            patcher = mock.patch.object(worker, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_safe_mode_off_releases_what_safe_mode_held(self):
        router.handle("safe mode")
        t = tasks.create("model work", model_class="B")
        worker.work(1)
        self.assertEqual(tasks.get(t)["last_error"], "held by safe mode")
        self.assertNotIn("requeued", worker.work(0))
        router.handle("safe mode off")
        self.assertEqual(worker.work(0)["requeued"], [t])

    def test_budget_hold_lifts_only_when_spend_is_back_under(self):
        real = metrics.budget_status
        t = tasks.create("paid work", model_class="B")
        with mock.patch.object(metrics, "budget_status", lambda: dict(real(), day_over=True)):
            worker.work(1)
            self.assertIn("budget ceiling", tasks.get(t)["blockers"])
            self.assertNotIn("requeued", worker.work(0))
        self.assertEqual(worker.work(0)["requeued"], [t])


class ExactControlWordsTest(AionTest):
    def test_only_the_exact_command_turns_automation_back_on(self):
        db.set_meta("paused", "1")
        db.set_meta("safe_mode", "1")
        for text in ("let's continue this tomorrow", "do not resume yet",
                     "do not turn safe mode off", "never leave safe mode"):
            router.handle(text)
            self.assertTrue(router.is_paused(), text)
            self.assertTrue(router.is_safe_mode(), text)
        router.handle("Resume")
        router.handle("safe mode off.")
        self.assertFalse(router.is_paused())
        self.assertFalse(router.is_safe_mode())


if __name__ == "__main__":
    unittest.main()
