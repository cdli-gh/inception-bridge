"""End-to-end over real HTTP: stdlib server + fake backends."""

import http.client
import json
import logging
import tempfile
import threading
import unittest
from pathlib import Path

from inception_bridge.export_service import ExportService
from inception_bridge.server import BridgeHandler, make_server
from inception_bridge.submitter import DirectorySubmitter

from test_service import make_service


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.service, cls.inception, cls.cdli = make_service(cls.tmp.name)
        cls.service.config.listen_port = 0  # ephemeral
        cls.service.config.api_key = "sesame"
        cls.service.config.webhook_token = "hook-token"
        cls.exports = ExportService(
            config=cls.service.config, aero=cls.service.aero,
            cdli=cls.service.cdli, ledger=cls.service.ledger,
            submitter=DirectorySubmitter(
                Path(cls.tmp.name) / "submissions"))
        cls.server = make_server(cls.service.config, cls.service,
                                 cls.exports)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def request(self, method, path, body=None, api_key="sesame"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        headers = {"Content-Type": "application/json"}
        if api_key is not None:
            headers["X-Api-Key"] = api_key
        conn.request(method, path,
                     body=json.dumps(body) if body is not None else None,
                     headers=headers)
        resp = conn.getresponse()
        payload = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, payload

    def test_health_needs_no_key(self):
        status, payload = self.request("GET", "/health", api_key=None)
        self.assertEqual((status, payload["status"]), (200, "ok"))

    def test_annotate_end_to_end(self):
        status, payload = self.request(
            "POST", "/annotate",
            {"p_number": "P115087", "user": "epp"})
        self.assertEqual(status, 201, payload)
        self.assertIn("deep_link", payload)
        status, payload = self.request("GET", "/texts/P115087")
        self.assertEqual(status, 200)
        self.assertEqual(payload["p_number"], "P115087")

    def test_annotate_passes_the_pass_on(self):
        status, payload = self.request(
            "POST", "/annotate",
            {"p_number": "P100065", "user": "epp", "pass": "spelling"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "unknown_pass")

    def test_bad_api_key_rejected(self):
        status, payload = self.request(
            "POST", "/annotate",
            {"p_number": "P115087", "user": "epp"}, api_key="wrong")
        self.assertEqual(status, 401)
        self.assertEqual(payload["code"], "unauthorized")

    def test_malformed_body(self):
        status, payload = self.request("POST", "/annotate",
                                       {"nope": True})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "bad_request")

    def test_roles_of_a_person_from_the_site(self):
        status, payload = self.request(
            "POST", "/people/rita/roles", {"roles": ["curator"]})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["inception_user"], "rita")
        self.assertTrue(all(change["granted"] == ["CURATOR"]
                            for change in payload["changes"]))

    def test_roles_of_a_person_need_a_list(self):
        status, payload = self.request(
            "POST", "/people/rita/roles", {"roles": "curator"})
        self.assertEqual(status, 400)

    def test_roles_of_a_person_need_the_key(self):
        status, _ = self.request("POST", "/people/rita/roles",
                                 {"roles": []}, api_key="wrong")
        self.assertEqual(status, 401)

    def test_the_webhook_token_stays_out_of_the_log(self):
        handler = object.__new__(BridgeHandler)
        handler.client_address = ("127.0.0.1", 0)
        level_disabled_by_other_tests = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        try:
            with self.assertLogs("bridge.server", level="INFO") as logs:
                handler.log_message('"%s" %s %s',
                                    "POST /webhook?token=hook-token "
                                    "HTTP/1.1", "200", "-")
        finally:
            logging.disable(level_disabled_by_other_tests)
        self.assertIn("token=<hidden>", logs.output[0])
        self.assertNotIn("hook-token", logs.output[0])

    def test_unknown_endpoint(self):
        status, payload = self.request("GET", "/nope")
        self.assertEqual(status, 404)

    def test_webhook_with_token_param(self):
        status, payload = self.request(
            "POST", "/annotate",
            {"p_number": "P116238", "user": "epp"})
        self.assertEqual(status, 201, payload)
        document_id = int(payload["document_id"])
        status, payload = self.request(
            "POST", "/webhook?token=hook-token",
            {"documentState": "CURATION_FINISHED",
             "documentName": "P116238.conllu",
             "projectId": 1, "documentId": document_id,
             "timestamp": "42",
             "projectName": "linguistic annotation Sumerian"},
            api_key=None)
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["status"], "submitted")
        status, payload = self.request(
            "GET", "/submissions?status=submitted")
        self.assertEqual(status, 200)
        self.assertTrue(any(s["p_number"] == "P116238"
                            for s in payload["submissions"]))

    def test_webhook_bad_token_rejected(self):
        status, payload = self.request(
            "POST", "/webhook?token=wrong",
            {"documentState": "CURATION_FINISHED",
             "documentName": "P116238.conllu"},
            api_key=None)
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
