"""Owner-visible promises that were found broken in the 2026-12-23 audit."""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.base import AionTest
from aion_core import backup, cli, health, reports, router, tasks, worker

REPO = Path(__file__).resolve().parent.parent


class InboxTest(AionTest):
    def test_chat_saved_for_triage_is_never_sent_to_a_model(self):
        router.handle("remind me about the Sharma quotation next week")
        saved = tasks.by_status("INBOX")[0]["task_id"]
        with mock.patch.object(worker, "cloud_command", return_value="echo {prompt_file}"), \
                mock.patch.object(worker, "ollama_available", return_value=True), \
                mock.patch.object(worker, "run_ollama") as local, \
                mock.patch.object(worker, "run_cloud") as cloud:
            worker.work(5)
        local.assert_not_called()
        cloud.assert_not_called()
        self.assertEqual(tasks.get(saved)["status"], "INBOX")
        self.assertIn(saved, reports.task_list())
        tasks.requeue(saved)
        self.assertEqual(tasks.next_task()["task_id"], saved)


class RequeueTest(AionTest):
    def update_ready(self, task_id):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(["task-update", task_id, "--status", "READY"])

    def test_explicit_ready_makes_a_held_task_runnable(self):
        t = tasks.create("held")
        tasks.update(t, status="WAITING", blockers="budget ceiling (STOP)")
        self.assertEqual(self.update_ready(t), 0)
        self.assertEqual(tasks.next_task()["task_id"], t)

    def test_explicit_ready_does_not_lift_an_architecture_hold(self):
        t = tasks.create("gated")
        tasks.fail(t, "authority-gate refused a protected path")
        self.assertEqual(self.update_ready(t), 2)
        self.assertEqual(tasks.get(t)["status"], "NEEDS_REVIEW")


class BackupAgeTest(AionTest):
    def test_an_old_backup_is_not_healthy(self):
        path = backup.create()
        self.assertTrue(health.check_backup()["ok"])
        old = time.time() - (health.BACKUP_MAX_AGE_DAYS + 1) * 86400
        os.utime(path, (old, old))
        result = health.check_backup()
        self.assertFalse(result["ok"])
        self.assertIn("days old", result["detail"])


class MaintenanceTest(unittest.TestCase):
    def run_with(self, failing):
        """The real script against a stub `aion` that fails one verb."""
        root = Path(tempfile.mkdtemp(prefix="aion-maint-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / "scripts").mkdir()
        shutil.copy(REPO / "scripts" / "maintenance.sh", root / "scripts")
        (root / "scripts" / "sync_project_evidence.py").write_text("")
        stub = root / "aion"
        stub.write_text(f'#!/bin/sh\necho "$*" >> "{root}/calls"\n[ "$1" != "{failing}" ]\n')
        stub.chmod(0o755)
        result = subprocess.run(["bash", str(root / "scripts" / "maintenance.sh")],
                                capture_output=True, text=True, timeout=60)
        return result.returncode, (root / "calls").read_text()

    def test_a_failed_backup_fails_the_night_and_is_named(self):
        code, calls = self.run_with("backup")
        self.assertEqual(code, 1)
        self.assertIn("backup and restore test failed", calls)
        self.assertNotIn("nightly maintenance clean", calls)
        self.assertIn("learnrepo-run", calls)  # later steps still run

    def test_a_clean_night_is_still_clean(self):
        code, calls = self.run_with("none")
        self.assertEqual(code, 0)
        self.assertIn("nightly maintenance clean", calls)


if __name__ == "__main__":
    unittest.main()
