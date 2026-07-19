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

    def __call__(self, method, url, headers, body):
        self.calls.append(f"{method} {url}")
        path = url.split("/api/aero/v1", 1)[1].split("?", 1)[0]
        if method == "GET" and path == "/projects":
            return 200, aero_envelope(self.projects)
        match = re.fullmatch(r"/projects/(\d+)/documents", path)
        if match:
            pid = int(match.group(1))
            if method == "GET":
                return 200, aero_envelope(self.documents[pid])
            if method == "POST":
                self.imported_payloads.append(body)
                name = re.search(
                    rb'name="name"\r\n\r\n(.+?)\r\n', body).group(1)
                doc = {"id": self.next_document_id,
                       "name": name.decode("utf-8"), "state": "NEW"}
                self.next_document_id += 1
                self.documents[pid].append(doc)
                return 201, aero_envelope(doc)
        match = re.fullmatch(r"/projects/(\d+)/permissions", path)
        if match and method == "GET":
            return 200, aero_envelope(self.permissions[int(match.group(1))])
        match = re.fullmatch(r"/projects/(\d+)/permissions/([^/]+)", path)
        if match and method == "POST":
            pid, user = int(match.group(1)), match.group(2)
            entry = {"user": user, "roles": ["ANNOTATOR"]}
            self.permissions[pid].append(entry)
            return 201, aero_envelope([entry])
        return 404, b"{}"


class FakeCdli:
    """Serves the golden corpus with content negotiation."""

    def __init__(self):
        self.languages: dict[int, list[dict]] = {}
        self.conll: dict[int, str] = {}
        self.atf: dict[int, str] = {}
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
