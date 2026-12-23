"""Sensitive tasks never reach a model outside this machine (TR-S-02, ISSUE-051)."""
from unittest.mock import patch

from aion_core import db, tasks, worker
from tests.base import AionTest

CONTEXT = {"source_revision": "x", "status": "built", "json_path": "x", "markdown": "context"}
CLOUD = "bash scripts/aion_codex_worker.sh {prompt_file}"


class DataClassEgressTest(AionTest):
    def setUp(self):
        super().setUp()
        db.set_meta("cloud_worker_cmd", CLOUD)
        for target, value in (("prepare_task_context", dict(CONTEXT)), ("ollama_available", False)):
            p = patch(f"aion_core.worker.{target}", return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = patch("aion_core.worker.run_cloud",
                  return_value={"ok": True, "output": "answer", "cmd": "stub"})
        self.cloud = p.start()
        self.addCleanup(p.stop)

    def _task(self, data_class, model_class):
        return tasks.create(f"{data_class} {model_class}", data_class=data_class,
                            model_class=model_class, kind="code", success_criteria="x")

    def test_sensitive_tasks_wait_and_send_nothing(self):
        for data_class in ("CONFIDENTIAL", "SECRET"):
            for model_class in ("A", "B"):
                with self.subTest(data_class=data_class, model_class=model_class):
                    t = self._task(data_class, model_class)
                    self.assertEqual(worker.work(max_tasks=1)["results"][0]["status"], "WAITING")
                    self.assertEqual(tasks.get(t)["blockers"], worker.DATA_CLASS_HOLD)
                    self.assertEqual(tasks.get(t)["retry_count"], 0)
        self.cloud.assert_not_called()

    def test_held_task_is_not_requeued_for_the_cloud_worker(self):
        t = self._task("SECRET", "B")
        worker.work(max_tasks=1)
        self.assertEqual(worker.work(max_tasks=1)["attempted"], 0)
        self.assertEqual(tasks.get(t)["status"], "WAITING")

    def test_unknown_or_empty_class_is_held(self):
        for value in ("", None, "PRIVATE"):
            self.assertFalse(worker.cloud_allowed({"data_class": value}), value)

    def test_public_and_internal_still_reach_the_cloud_worker(self):
        for data_class in ("PUBLIC", "INTERNAL"):
            self._task(data_class, "B")
        worker.work(max_tasks=2)
        self.assertEqual(self.cloud.call_count, 2)

    def test_local_model_still_handles_sensitive_class_a(self):
        self._task("SECRET", "A")
        with patch("aion_core.worker.ollama_available", return_value=True), \
                patch("aion_core.worker.run_ollama",
                      return_value={"ok": True, "output": "local", "model": "m"}) as local:
            worker.work(max_tasks=1)
        local.assert_called_once()
        self.cloud.assert_not_called()

    def test_failed_local_model_does_not_fall_back_to_the_cloud(self):
        self._task("SECRET", "A")
        with patch("aion_core.worker.ollama_available", return_value=True), \
                patch("aion_core.worker.run_ollama",
                      return_value={"ok": False, "output": "down", "model": "m"}):
            worker.work(max_tasks=3)
        worker.work(max_tasks=3)
        self.cloud.assert_not_called()

    def test_preview_says_held(self):
        self._task("CONFIDENTIAL", "B")
        self.assertIn("held", worker.work(max_tasks=1, dry_run=True)["results"][0]["would"])
