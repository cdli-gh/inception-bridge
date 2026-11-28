"""Submission backends for the export path (plan Phase 4).

A finished curation becomes a SubmissionBundle: the CDLI-CoNLL text
plus provenance. Submitters turn a bundle into something reviewable
and return a reference string:

* DirectorySubmitter (default): drops <p>.conll + provenance.json into
  a per-submission directory; a cron or a human picks it up. No
  credentials, works everywhere, and is what dev uses.
* GitHubSubmitter: branch + commit + pull request against the data
  repo via the REST API (bot account token from the environment).

Both sit behind the same interface, so swapping in the future ingest
API is one adapter (plan: deferred tracks).
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .transport import TransportError, urllib_transport

Transport = Callable[[str, str, dict, bytes | None], tuple[int, bytes]]


@dataclass
class SubmissionBundle:
    event_key: str
    p_number: str
    project: str
    cdli_conll: str
    provenance: dict

    def title(self) -> str:
        return f"Annotation of {self.p_number} from INCEpTION " \
               f"({self.project})"

    def description(self) -> str:
        prov = self.provenance
        annotators = ", ".join(
            a.get("cdli_user") or a.get("inception_user", "?")
            for a in prov.get("annotators", [])) or "unknown"
        lines = [
            f"Annotation round trip for {self.p_number}.",
            "",
            f"* CDLI annotators: {annotators}",
            f"* INCEpTION project: {self.project}",
            f"* Imported: {prov.get('import', {}).get('imported_at')} "
            f"from {prov.get('import', {}).get('source_kind')} "
            f"by {prov.get('import', {}).get('cdli_user')}",
            f"* Curation event: "
            f"{prov.get('event', {}).get('state')} at "
            f"{prov.get('event', {}).get('timestamp')}",
        ]
        if prov.get("source_drift"):
            lines.append(
                "* NOTE: the CDLI source changed after import; "
                "tokenisation still matches, review with care.")
        return "\n".join(lines)


class Submitter(Protocol):
    def submit(self, bundle: SubmissionBundle) -> str:
        """Deliver the bundle; return a reference (URL or path)."""


class DeliveryRefused(Exception):
    """The site answered a delivery with a refusal of its own (an
    annotator without an author record, an annotation its checker
    turns down): trying again would change nothing."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


class CdliSubmitter:
    """Delivers into the review queue of the CDLI site: one update of
    the text's annotation, waiting for review, credited to the
    annotators, with the merge report for the reviewer."""

    ADDRESS = "/inception/submissions"
    REFERENCE_OF_AN_UNCHANGED_ANNOTATION = "unchanged"

    def __init__(self, cdli):
        self.cdli = cdli

    def submit(self, bundle: SubmissionBundle) -> str:
        status, answer = self.cdli.post_json(self.ADDRESS, {
            "p_number": bundle.p_number,
            "pass": bundle.provenance.get("pass"),
            "annotation": bundle.cdli_conll,
            "event_key": bundle.event_key,
            "annotators": [
                {"cdli_user": annotator.get("cdli_user"),
                 "inception_user": annotator.get("inception_user")}
                for annotator in bundle.provenance.get("annotators", [])],
            "provenance": bundle.provenance,
        })
        if status in (200, 201):
            if answer.get("status") == "unchanged":
                return self.REFERENCE_OF_AN_UNCHANGED_ANNOTATION
            return str(answer.get("url") or answer.get("path") or "")
        if 400 <= status < 500:
            raise DeliveryRefused(
                str(answer.get("code") or status),
                str(answer.get("message") or "the site refused the "
                    "delivery"))
        raise TransportError(
            f"CDLI {self.ADDRESS} returned {status}: "
            f"{answer.get('code') or answer.get('message') or ''}")


class DirectorySubmitter:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)

    def submit(self, bundle: SubmissionBundle) -> str:
        target = self.directory / f"{bundle.p_number}-{bundle.event_key}"
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{bundle.p_number}.conll").write_text(
            bundle.cdli_conll, encoding="utf-8")
        (target / "provenance.json").write_text(
            json.dumps(bundle.provenance, indent=2, sort_keys=True)
            + "\n", encoding="utf-8")
        return str(target)


class GitHubSubmitter:
    """Open a pull request per submission on the data repository."""

    def __init__(self, repo: str, token: str,
                 base_branch: str = "master",
                 path_template: str = "conll/{p_number}.conll",
                 api_url: str = "https://api.github.com",
                 transport: Transport = urllib_transport):
        self.repo = repo
        self.token = token
        self.base_branch = base_branch
        self.path_template = path_template
        self.api_url = api_url.rstrip("/")
        self.transport = transport

    def _call(self, method: str, path: str,
              body: dict | None = None,
              ok: tuple[int, ...] = (200, 201)) -> dict:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        }
        payload = json.dumps(body).encode("utf-8") if body is not None \
            else None
        status, data = self.transport(
            method, self.api_url + path, headers, payload)
        if status not in ok:
            raise TransportError(
                f"GitHub {method} {path} returned {status}: "
                f"{data[:500]!r}")
        return json.loads(data.decode("utf-8")) if data else {}

    def submit(self, bundle: SubmissionBundle) -> str:
        branch = f"inception/{bundle.p_number}-{bundle.event_key[:10]}"
        base = self._call(
            "GET", f"/repos/{self.repo}/git/ref/heads/{self.base_branch}")
        self._call("POST", f"/repos/{self.repo}/git/refs", {
            "ref": f"refs/heads/{branch}",
            "sha": base["object"]["sha"],
        })
        path = self.path_template.format(p_number=bundle.p_number)
        existing = self._call(
            "GET", f"/repos/{self.repo}/contents/{path}?ref={branch}",
            ok=(200, 404))
        content_body = {
            "message": bundle.title(),
            "content": base64.b64encode(
                bundle.cdli_conll.encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if existing.get("sha"):
            content_body["sha"] = existing["sha"]
        self._call("PUT", f"/repos/{self.repo}/contents/{path}",
                   content_body)
        pull = self._call("POST", f"/repos/{self.repo}/pulls", {
            "title": bundle.title(),
            "head": branch,
            "base": self.base_branch,
            "body": bundle.description(),
        })
        return pull.get("html_url", branch)
