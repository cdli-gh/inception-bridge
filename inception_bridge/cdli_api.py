"""Client for the CDLI framework API.

Uses the framework's content negotiation on /artifacts/{id}:
Accept: text/x-cdli-conll for the annotation, application/json for
metadata (which includes the languages association used for routing).
A text without annotation has no cdli-conll representation; that comes
back as NoAnnotation, never as an empty import.
"""

from __future__ import annotations

import json
import re
from typing import Callable

from .transport import TransportError, urllib_transport

Transport = Callable[[str, str, dict, bytes | None], tuple[int, bytes]]

_P_NUMBER = re.compile(r"^P?(\d{1,7})$", re.IGNORECASE)


class ArtifactNotFound(Exception):
    pass


class NoAnnotation(Exception):
    """The artifact has no stored CDLI-CoNLL annotation."""


class NoInscription(Exception):
    """The artifact has no ATF transliteration either."""


def normalize_p(value: str | int) -> tuple[str, int]:
    """Return (canonical "Pnnnnnn", numeric id) or raise ValueError."""
    match = _P_NUMBER.match(str(value).strip())
    if not match:
        raise ValueError(f"not a P-number: {value!r}")
    numeric = int(match.group(1))
    if numeric == 0:
        raise ValueError(f"not a P-number: {value!r}")
    return f"P{numeric:06d}", numeric


class CdliClient:
    def __init__(self, base_url: str,
                 transport: Transport = urllib_transport,
                 host_header: str | None = None,
                 api_key: str | None = None):
        # The framework serves host-dependent responses, and inside
        # docker the URL host is a container name it does not know;
        # host_header carries the vhost name it expects.
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.host_header = host_header
        # The key the site and the bridge share; the site asks for it
        # on every address under /inception/.
        self.api_key = api_key

    def post_json(self, path: str, data: dict) -> tuple[int, dict]:
        """POST to one of the site's /inception/ addresses; the status
        and the JSON answer (empty when the answer is no JSON)."""
        headers = {"Accept": "application/json",
                   "Content-Type": "application/json"}
        if self.host_header:
            headers["Host"] = self.host_header
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        status, payload = self.transport(
            "POST", self.base_url + path, headers,
            json.dumps(data, ensure_ascii=False).encode("utf-8"))
        try:
            answer = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            answer = {}
        return status, answer if isinstance(answer, dict) else {}

    def rules(self, annotation: str, language: str) -> list[dict]:
        """What the site's role and frame rules give on an annotation:
        ``{"word", "role", "frame", "triggered_by"}`` for each word
        concerned. The site writes nothing."""
        status, answer = self.post_json(
            "/inception/rules",
            {"annotation": annotation, "language": language})
        if status != 200 or not isinstance(answer.get("words"), list):
            raise TransportError(
                f"CDLI rules returned {status}: "
                f"{answer.get('code') or answer.get('message') or ''}")
        return answer["words"]

    def _get(self, path: str, accept: str) -> tuple[int, bytes]:
        headers = {"Accept": accept}
        if self.host_header:
            headers["Host"] = self.host_header
        return self.transport(
            "GET", self.base_url + path, headers, None)

    def metadata(self, numeric_id: int) -> dict:
        status, payload = self._get(
            f"/artifacts/{numeric_id}", "application/json")
        if status == 404:
            raise ArtifactNotFound(f"artifact {numeric_id} not found")
        if status != 200:
            raise TransportError(
                f"CDLI metadata for {numeric_id} returned {status}")
        data = json.loads(payload.decode("utf-8"))
        # The framework serializes a single artifact as a one-element
        # array; unwrap it so callers always get the artifact object.
        if isinstance(data, list):
            if not data:
                raise ArtifactNotFound(f"artifact {numeric_id} not found")
            data = data[0]
        return data

    def cdli_conll(self, numeric_id: int) -> str:
        status, payload = self._get(
            f"/artifacts/{numeric_id}", "text/x-cdli-conll")
        if status == 404:
            raise ArtifactNotFound(f"artifact {numeric_id} not found")
        if status == 406 or (status == 200 and not payload.strip()):
            raise NoAnnotation(
                f"artifact {numeric_id} has no CDLI-CoNLL annotation")
        if status != 200:
            raise TransportError(
                f"CDLI cdli-conll for {numeric_id} returned {status}")
        return payload.decode("utf-8")

    def atf(self, numeric_id: int) -> str:
        status, payload = self._get(
            f"/artifacts/{numeric_id}", "text/x-c-atf")
        if status == 404:
            raise ArtifactNotFound(f"artifact {numeric_id} not found")
        if status == 406 or (status == 200 and not payload.strip()):
            raise NoInscription(
                f"artifact {numeric_id} has no transliteration")
        if status != 200:
            raise TransportError(
                f"CDLI atf for {numeric_id} returned {status}")
        return payload.decode("utf-8")


def atf_language(atf: str) -> str | None:
    """First "#atf: lang" code, lowercased; None when absent."""
    match = re.search(r"^#atf:\s*lang\s+(\S+)", atf, re.MULTILINE)
    return match.group(1).strip().lower() if match else None


def languages_of(metadata: dict) -> list[dict]:
    """Language entries from artifact JSON; unwraps nested join rows."""
    artifact = metadata.get("artifact", metadata)
    languages = artifact.get("languages") or []
    entries = []
    for lang in languages:
        if not isinstance(lang, dict):
            continue
        inner = lang.get("language")
        entries.append(inner if isinstance(inner, dict) else lang)
    return entries
