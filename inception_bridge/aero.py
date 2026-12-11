"""Client for INCEpTION's remote API (AERO, /api/aero/v1).

Endpoint shapes follow the AERO spec as implemented by INCEpTION
(responses wrap the payload in {"messages": [...], "body": ...}).
The permissions call is the one most likely to vary between INCEpTION
versions; the pilot pins the instance version and the integration tests
in tests/integration/ (run manually against staging) are the authority.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Callable
from urllib.parse import quote

from .transport import TransportError, multipart, urllib_transport

log = logging.getLogger("bridge.aero")

Transport = Callable[[str, str, dict, bytes | None], tuple[int, bytes]]


class AccountUnknownToInception(TransportError):
    """INCEpTION has no account of that name. With the sign-in through
    CDLI, the account is made at the person's first sign-in."""


class AeroClient:
    def __init__(self, base_url: str, username: str, password: str,
                 deep_link_template: str =
                 "{url}/p/{project_id}/annotate/{document_id}",
                 transport: Transport = urllib_transport):
        self.base_url = base_url.rstrip("/")
        self.api_base = self.base_url + "/api/aero/v1"
        self.deep_link_template = deep_link_template
        self.transport = transport
        token = base64.b64encode(
            f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"

    def _request(self, method: str, path: str,
                 body: bytes | None = None,
                 content_type: str | None = None,
                 ok: tuple[int, ...] = (200, 201)) -> dict | list | None:
        headers = {"Authorization": self.auth_header,
                   "Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        url = self.api_base + path
        status, payload = self.transport(method, url, headers, body)
        if status not in ok:
            raise TransportError(
                f"INCEpTION {method} {path} returned {status}: "
                f"{payload[:500]!r}", status=status)
        if not payload:
            return None
        envelope = json.loads(payload.decode("utf-8"))
        return envelope.get("body") if isinstance(envelope, dict) else envelope

    # -- projects ----------------------------------------------------

    def list_projects(self) -> list[dict]:
        return self._request("GET", "/projects") or []

    def find_project(self, name_or_slug: str) -> dict | None:
        """Match a routing-table value against project slug, name,
        title or id. INCEpTION 42.2 lists the slug under "name" and the
        name people see under "title"."""
        wanted = name_or_slug.lower()
        for project in self.list_projects():
            if wanted in self.names_of_the_project(project):
                return project
        return None

    @staticmethod
    def names_of_the_project(project: dict) -> set[str]:
        return {str(project.get(key, "")).lower()
                for key in ("id", "name", "slug", "title")
                if project.get(key) not in (None, "")}

    # -- documents ---------------------------------------------------

    def list_documents(self, project_id) -> list[dict]:
        return self._request(
            "GET", f"/projects/{project_id}/documents") or []

    def find_document(self, project_id, name: str) -> dict | None:
        for document in self.list_documents(project_id):
            if document.get("name") == name:
                return document
        return None

    def delete_document(self, project_id, document_id) -> None:
        self._request(
            "DELETE", f"/projects/{project_id}/documents/{document_id}",
            ok=(200, 204, 404))
        log.info("removed document %s from project %s",
                 document_id, project_id)

    def import_document(self, project_id, name: str, content: str,
                        fmt: str = "conllu") -> dict:
        body, content_type = multipart(
            fields={"name": name, "format": fmt},
            files={"content": (name, content.encode("utf-8"))})
        result = self._request(
            "POST", f"/projects/{project_id}/documents",
            body=body, content_type=content_type)
        if not isinstance(result, dict) or "id" not in result:
            raise TransportError(
                f"unexpected import response for {name!r}: {result!r}")
        return result

    def _request_raw(self, method: str, path: str) -> bytes:
        headers = {"Authorization": self.auth_header}
        status, payload = self.transport(
            method, self.api_base + path, headers, None)
        if status != 200:
            raise TransportError(
                f"INCEpTION {method} {path} returned {status}: "
                f"{payload[:500]!r}")
        return payload

    def export_curation(self, project_id, document_id,
                        fmt: str = "conllu") -> str:
        """The curated document as CoNLL-U text."""
        return self._request_raw(
            "GET",
            f"/projects/{project_id}/documents/{document_id}/curation"
            f"?format={fmt}").decode("utf-8")

    def export_annotation(self, project_id, document_id, username: str,
                          fmt: str = "conllu") -> str:
        """One annotator's document as CoNLL-U text."""
        return self._request_raw(
            "GET",
            f"/projects/{project_id}/documents/{document_id}"
            f"/annotations/{username}?format={fmt}").decode("utf-8")

    def list_annotations(self, project_id, document_id) -> list[dict]:
        """Per-annotator states for a document (for provenance)."""
        return self._request(
            "GET",
            f"/projects/{project_id}/documents/{document_id}"
            "/annotations") or []

    # -- permissions -------------------------------------------------

    def list_permissions(self, project_id) -> list[dict]:
        return self._request(
            "GET", f"/projects/{project_id}/permissions") or []

    def ensure_annotator(self, project_id, username: str) -> None:
        """Grant ANNOTATOR to username if not already present."""
        for entry in self.list_permissions(project_id):
            subject = entry.get("user") or entry.get("subject")
            roles = list(entry.get("permissions")
                         or entry.get("roles") or [])
            # INCEpTION 42.2 lists one entry per role, under "role"
            if entry.get("role"):
                roles.append(entry["role"])
            if subject == username and any(
                    str(r).upper().endswith("ANNOTATOR") for r in roles):
                return
        try:
            self._request(
                "POST",
                f"/projects/{project_id}/permissions/{username}"
                "?roles=ANNOTATOR",
                body=b"", ok=(200, 201, 204))
        except TransportError as err:
            # the project was listed just above, so a 404 is the account
            if err.status == 404:
                raise AccountUnknownToInception(
                    f"INCEpTION has no account {username!r}",
                    status=404) from err
            raise
        log.info("granted ANNOTATOR on project %s to %s",
                 project_id, username)

    def roles_of(self, project_id, username: str) -> set[str]:
        """The project roles username holds, as INCEpTION names them."""
        held: set[str] = set()
        for entry in self.list_permissions(project_id):
            if (entry.get("user") or entry.get("subject")) != username:
                continue
            roles = list(entry.get("permissions")
                         or entry.get("roles") or [])
            if entry.get("role"):
                roles.append(entry["role"])
            held.update(str(role).upper() for role in roles)
        return held

    def grant(self, project_id, username: str, role: str) -> None:
        self._request(
            "POST",
            f"/projects/{project_id}/permissions/{quote(username)}"
            f"?roles={role}",
            body=b"", ok=(200, 201, 204))
        log.info("granted %s on project %s to %s",
                 role, project_id, username)

    def revoke(self, project_id, username: str, role: str) -> None:
        self._request(
            "DELETE",
            f"/projects/{project_id}/permissions/{quote(username)}"
            f"?roles={role}",
            ok=(200, 204))
        log.info("removed %s on project %s from %s",
                 role, project_id, username)

    # -- links -------------------------------------------------------

    def deep_link(self, project: dict, document_id) -> str:
        return self.deep_link_template.format(
            url=self.base_url,
            project=project.get("slug") or project.get("id"),
            project_id=project.get("id"),
            document_id=document_id)
