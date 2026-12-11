"""In-memory fakes for the AERO and CDLI backends.

Both are transports (``(method, url, headers, body) -> (status,
bytes)``), so the real clients run their actual parsing/encoding code
in tests; only the network is faked.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"


def aero_envelope(body) -> bytes:
    return json.dumps({"messages": [], "body": body}).encode("utf-8")


class FakeInception:
    """Enough of AERO for the import path, with call recording."""

    def __init__(self):
        self.projects = [
            {"id": 1, "name": "linguistic annotation Sumerian",
             "slug": "la-sux"},
            {"id": 2, "name": "linguistic annotation Akkadian",
             "slug": "la-akk"},
        ]
        self.documents: dict[int, list[dict]] = {1: [], 2: []}
        self.permissions: dict[int, list[dict]] = {1: [], 2: []}
        self.next_document_id = 100
        self.imported_payloads: list[bytes] = []
        self.calls: list[str] = []
        # per-document CoNLL-U as INCEpTION would export it; seeded
        # with the imported content, tests overwrite to simulate work
        self.curated: dict[int, bytes] = {}
        self.annotations: dict[int, bytes] = {}
        self.annotators: dict[int, list[dict]] = {}
        self.unknown_users: set[str] = set()
        self.deleted_documents: list[int] = []

    def __call__(self, method, url, headers, body):
        self.calls.append(f"{method} {url}")
        path = url.split("/api/aero/v1", 1)[1].split("?", 1)[0]
        if method == "GET" and path == "/projects":
            return 200, aero_envelope(self.projects)
        match = re.fullmatch(
            r"/projects/\d+/documents/(\d+)/curation", path)
        if match and method == "GET":
            did = int(match.group(1))
            if did not in self.curated:
                return 404, b"no curation"
            return 200, self.curated[did]
        match = re.fullmatch(
            r"/projects/\d+/documents/(\d+)/annotations", path)
        if match and method == "GET":
            return 200, aero_envelope(
                self.annotators.get(int(match.group(1)), []))
        match = re.fullmatch(
            r"/projects/\d+/documents/(\d+)/annotations/([^/]+)", path)
        if match and method == "GET":
            did = int(match.group(1))
            if did not in self.annotations:
                return 404, b"no annotation"
            return 200, self.annotations[did]
        match = re.fullmatch(r"/projects/(\d+)/documents/(\d+)", path)
        if match and method == "DELETE":
            pid, did = int(match.group(1)), int(match.group(2))
            self.documents[pid] = [document for document in
                                   self.documents[pid]
                                   if document["id"] != did]
            self.deleted_documents.append(did)
            return 200, aero_envelope(None)
        match = re.fullmatch(r"/projects/(\d+)/documents", path)
        if match:
            pid = int(match.group(1))
            if method == "GET":
                return 200, aero_envelope(self.documents[pid])
            if method == "POST":
                self.imported_payloads.append(body)
                name = re.search(
                    rb'name="name"\r\n\r\n(.+?)\r\n', body).group(1)
                content = re.search(
                    rb'name="content".*?\r\n\r\n(.*?)\r\n--', body,
                    re.DOTALL).group(1)
                doc = {"id": self.next_document_id,
                       "name": name.decode("utf-8"), "state": "NEW"}
                self.next_document_id += 1
                self.documents[pid].append(doc)
                self.curated[doc["id"]] = content
                return 201, aero_envelope(doc)
        match = re.fullmatch(r"/projects/(\d+)/permissions", path)
        if match and method == "GET":
            return 200, aero_envelope(self.permissions[int(match.group(1))])
        match = re.fullmatch(r"/projects/(\d+)/permissions/([^/]+)", path)
        if match and method in ("POST", "DELETE"):
            pid, user = int(match.group(1)), match.group(2)
            role = re.search(r"roles=([A-Z_]+)", url)
            role = role.group(1) if role else "ANNOTATOR"
            if user in self.unknown_users:
                return 404, b'{"messages": [{"level": "ERROR"}]}'
            if method == "POST":
                entry = {"user": user, "role": role}
                self.permissions[pid].append(entry)
                return 201, aero_envelope([entry])
            self.permissions[pid] = [
                entry for entry in self.permissions[pid]
                if not (entry.get("user") == user
                        and role in [entry.get("role"),
                                     *entry.get("roles", [])])]
            return 200, aero_envelope([])
        return 404, b"{}"


class FakeGitHub:
    """Records the GitHub REST calls a submission makes."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.base_sha = "abc123"

    def __call__(self, method, url, headers, body):
        path = url.split("api.github.test", 1)[1]
        data = json.loads(body.decode("utf-8")) if body else None
        self.calls.append((method, path, data))
        if method == "GET" and "/git/ref/heads/" in path:
            return 200, json.dumps(
                {"object": {"sha": self.base_sha}}).encode("utf-8")
        if method == "GET" and "/contents/" in path:
            return 404, b"{}"
        if method == "POST" and path.endswith("/git/refs"):
            return 201, b"{}"
        if method == "PUT" and "/contents/" in path:
            return 201, b"{}"
        if method == "POST" and path.endswith("/pulls"):
            return 201, json.dumps(
                {"html_url": "https://github.test/pr/7"}).encode("utf-8")
        return 404, b"{}"


class FakeCdli:
    """Serves the golden corpus with content negotiation."""

    def __init__(self):
        self.languages: dict[int, list[dict]] = {}
        self.conll: dict[int, str] = {}
        self.atf: dict[int, str] = {}
        # the site's /inception/ addresses
        self.words_of_the_rules: list[dict] = []
        self.rules_status = 200
        self.rules_requests: list[dict] = []
        self.deliveries: list[dict] = []
        self.answer_to_a_delivery: tuple[int, dict] = (201, {
            "status": "submitted", "update_event_id": 7,
            "url": "http://cdli.test/update-events/7",
            "path": "/update-events/7"})
        for path in DATA.glob("*.conll"):
            numeric = int(path.stem.lstrip("P"))
            self.conll[numeric] = path.read_text(encoding="utf-8")
            self.languages[numeric] = [{"language": "Sumerian",
                                       "inline_code": "sux"}]
        for path in (DATA / "atf").glob("*.atf"):
            numeric = int(path.stem.lstrip("P"))
            self.atf[numeric] = path.read_text(encoding="utf-8")
            self.languages[numeric] = [{"language": "Sumerian",
                                       "inline_code": "sux"}]

    def __call__(self, method, url, headers, body):
        if method == "POST" and url.endswith("/inception/rules"):
            self.rules_requests.append(json.loads(body.decode("utf-8")))
            if self.rules_status != 200:
                return self.rules_status, b"{}"
            return 200, json.dumps(
                {"status": "ok", "language": "Sumerian",
                 "words": self.words_of_the_rules}).encode("utf-8")
        if method == "POST" and url.endswith("/inception/submissions"):
            self.deliveries.append(
                {"key": headers.get("X-Api-Key"),
                 "body": json.loads(body.decode("utf-8"))})
            status, answer = self.answer_to_a_delivery
            return status, json.dumps(answer).encode("utf-8")
        match = re.search(r"/artifacts/(\d+)$", url)
        if not match:
            return 404, b""
        numeric = int(match.group(1))
        if numeric not in self.languages:
            return 404, b""
        accept = headers.get("Accept", "")
        if accept == "application/json":
            return 200, json.dumps(
                {"id": numeric,
                 "languages": self.languages[numeric]}).encode("utf-8")
        if accept == "text/x-cdli-conll":
            if numeric not in self.conll:
                return 406, b""
            return 200, self.conll[numeric].encode("utf-8")
        if accept == "text/x-c-atf":
            if numeric not in self.atf:
                return 406, b""
            return 200, self.atf[numeric].encode("utf-8")
        return 406, b""
