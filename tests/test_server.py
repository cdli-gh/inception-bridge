"""End-to-end over real HTTP: stdlib server + fake backends."""

import http.client
import json
import tempfile
import threading
import unittest

from inception_bridge.server import make_server

from test_service import make_service


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.service, cls.inception, cls.cdli = make_service(cls.tmp.name)
        cls.service.config.listen_port = 0  # ephemeral
        cls.service.config.api_key = "sesame"
        cls.server = make_server(cls.service.config, cls.service)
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

    def test_unknown_endpoint(self):
        status, payload = self.request("GET", "/nope")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
