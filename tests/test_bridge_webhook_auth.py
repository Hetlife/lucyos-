"""The bridge's HTTP doors, driven over a real loopback socket."""
import hashlib
import hmac
import http.client
import json
import os
import threading
import unittest
from unittest import mock

from tests.base import AionTest
from aion_core import approvals, tasks
from bridges import http_server, whatsapp_bridge as bridge

TOKEN, OWNER = "bridge-token-for-tests", "15551234567"


class HttpCase(AionTest):
    def serve(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = server.server_address

    def request(self, method, path="/", body=None, headers=None):
        conn = http.client.HTTPConnection(*self.address, timeout=10)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()


class WebhookTest(HttpCase):
    def start(self, expected=TOKEN):
        handler = type("H", (bridge.Handler,), {"secret_token": expected, "allowed_sender": OWNER})
        self.serve(bridge.LocalHTTPServer(("127.0.0.1", 0), handler))
        self.approval = approvals.create("spend money")

    def post(self, body=None, given=TOKEN, kind="application/json"):
        payload = {"message": f"APPROVE {self.approval}", "from": OWNER, "id": "m1"}
        payload.update(body or {})
        sent = {"X-Bridge-Token": given, "Content-Type": kind}
        return self.request("POST", body=json.dumps(payload), headers=sent)[0]

    def status(self):
        return approvals.get(self.approval)["status"]

    def test_the_owner_with_the_token_can_approve(self):
        self.start()
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.status(), "APPROVED")

    def test_everyone_else_is_refused_and_decides_nothing(self):
        self.start()
        self.assertEqual(self.post({"from": "15557654321"}), 403)
        self.assertEqual(self.post({"from": ""}), 403)
        self.assertEqual(self.post(given="wrong"), 401)
        self.assertEqual(self.post(given="caf\xe9"), 401)
        self.assertEqual(self.post(kind="text/plain"), 415)
        self.assertEqual(self.status(), "PENDING")

    def test_no_configured_token_authorizes_nobody(self):
        self.start(expected="")
        self.assertEqual(self.post(given=""), 401)
        self.assertEqual(self.status(), "PENDING")

    def test_malformed_requests_get_an_answer_not_a_dropped_connection(self):
        self.start()
        headers = {"X-Bridge-Token": TOKEN, "Content-Type": "application/json"}
        self.assertEqual(self.request("POST", body="[1]", headers=headers)[0], 400)
        for length in ("-1", "many"):
            self.assertEqual(self.request("POST", headers={**headers, "Content-Length": length})[0], 400)

    def test_refuses_to_start_without_token_and_sender(self):
        for present in ("WHATSAPP_BRIDGE_TOKEN", "WHATSAPP_ALLOWED_SENDER"):
            env = {name: "" for name in bridge.WEBHOOK_ENV_REQUIRED}
            env[present] = "x"
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(bridge, "LocalHTTPServer") as server:
                self.assertEqual(bridge.run_webhook("127.0.0.1", 0), 2)
            server.assert_not_called()


class CloudReplyTest(HttpCase):
    def setUp(self):
        super().setUp()
        self.client = mock.Mock()
        handler = type("C", (bridge.CloudHandler,), {
            "app_secret": "app", "verify_token": "verify", "allowed_sender": OWNER,
            "client": self.client})
        self.serve(bridge.LocalHTTPServer(("127.0.0.1", 0), handler))

    def deliver(self, text, message_id="wamid.1"):
        raw = json.dumps({"entry": [{"changes": [{"value": {"messages": [
            {"id": message_id, "from": OWNER, "type": "text", "text": {"body": text}}]}}]}]}).encode()
        signature = "sha256=" + hmac.new(b"app", raw, hashlib.sha256).hexdigest()
        return self.request("POST", body=raw, headers={"X-Hub-Signature-256": signature})[0]

    def test_a_reply_that_failed_to_send_is_sent_on_retry_and_runs_once(self):
        self.client.send_text.side_effect = [RuntimeError("Cloud API returned HTTP 503"), None]
        self.assertEqual(self.deliver("remind me about the quotation"), 500)
        self.assertEqual(self.deliver("remind me about the quotation"), 200)
        first, second = self.client.send_text.call_args_list
        self.assertEqual(first, second)
        self.assertEqual(len(tasks.by_status("INBOX")), 1)
        self.assertEqual(self.deliver("remind me about the quotation"), 200)
        self.assertEqual(self.client.send_text.call_count, 2)

    def test_non_ascii_credentials_are_refused_cleanly(self):
        self.assertEqual(self.request(
            "GET", "/?hub.mode=subscribe&" + "hub.verify_token" + "=%C3%A9")[0], 403)


class InterfaceTokenTest(HttpCase):
    def test_non_ascii_bearer_is_unauthorized(self):
        self.serve(http_server.build_server("127.0.0.1", 0, token="tok"))
        self.assertEqual(self.request(
            "GET", "/api/status", headers={"Authorization": "Bearer caf\xe9"})[0], 401)


if __name__ == "__main__":
    unittest.main()
