"""The bridge's import flow (plan Phase 2).

``BridgeService.annotate`` implements POST /annotate: resolve the
INCEpTION user, route by artifact language, ensure membership, dedupe,
convert, import, record in the ledger, hand back the deep link. Every
outcome is a Result carrying an HTTP status plus a machine-readable
code, so the CDLI-side button (Phase 3) can show precise messages.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field

from . import (atf_skeleton, cdli_conll, formats, roles_and_frames,
               webanno_tsv)
from .aero import AccountUnknownToInception, AeroClient
from .cdli_api import (ArtifactNotFound, CdliClient, NoAnnotation,
                       NoInscription, atf_language, languages_of,
                       normalize_p)
from .config import BridgeConfig
from .ledger import ImportRecord, Ledger, utcnow
from .passes import PASSES, ROLES
from .transport import TransportError

log = logging.getLogger("bridge.service")


@dataclass
class Result:
    http_status: int
    payload: dict = field(default_factory=dict)

    @staticmethod
    def error(http_status: int, code: str, message: str,
              **extra) -> "Result":
        return Result(http_status,
                      {"status": "error", "code": code,
                       "message": message, **extra})


def fetch_source(cdli: CdliClient, canonical: str,
                 numeric: int) -> tuple[str, str]:
    """Current canonical CDLI-CoNLL for a text, as (text, source_kind).

    Prefers the stored annotation; falls back to an ATF skeleton.
    Raises ArtifactNotFound / NoInscription / ConversionError.
    Used by the import path and by export-time reconciliation, so both
    sides agree on what "the source" is.
    """
    try:
        return cdli.cdli_conll(numeric), "annotation"
    except NoAnnotation:
        atf = cdli.atf(numeric)
        document = atf_skeleton.skeleton_from_atf(
            atf, canonical, source=canonical)
        return cdli_conll.serialize(document), "atf-skeleton"


class BridgeService:
    def __init__(self, config: BridgeConfig, aero: AeroClient,
                 cdli: CdliClient, ledger: Ledger):
        self.config = config
        self.aero = aero
        self.cdli = cdli
        self.ledger = ledger

    # -- routing -----------------------------------------------------

    def routing_of(self, annotation_pass: str | None) -> dict[str, str]:
        """Language key -> project, for a pass or for documents sent
        with every field open."""
        if annotation_pass is None:
            return self.config.routing
        return self.config.routing_of_the_passes.get(annotation_pass, {})

    def route(self, metadata: dict, annotation_pass: str | None = None
              ) -> tuple[str | None, list[str]]:
        """Project for an artifact's languages, plus the matched keys.

        Multiple routed languages (bilinguals) resolve by
        language_priority order and are logged; no routed language
        yields None (unsupported_language).
        """
        routing = self.routing_of(annotation_pass)
        matches: dict[str, str] = {}  # language key -> project
        for language in languages_of(metadata):
            for key_field in ("language", "protocol_code", "inline_code"):
                key = str(language.get(key_field) or "").strip().lower()
                if key and key in routing:
                    matches.setdefault(key, routing[key])
        if not matches:
            return None, []
        keys = sorted(
            matches,
            key=lambda k: (self.config.language_priority.index(k)
                           if k in self.config.language_priority
                           else len(self.config.language_priority), k))
        if len(set(matches.values())) > 1:
            log.info("multiple routed languages %s; picking %s",
                     sorted(matches), keys[0])
        return matches[keys[0]], keys

    # -- the flow ----------------------------------------------------

    def annotate(self, p_number: str, cdli_user: str,
                 inception_user: str | None = None,
                 annotation_pass: str | None = None) -> Result:
        try:
            canonical, numeric = normalize_p(p_number)
        except ValueError:
            return Result.error(400, "bad_p_number",
                                f"{p_number!r} is not a P-number")
        if annotation_pass is not None and annotation_pass not in PASSES:
            return Result.error(
                400, "unknown_pass",
                f"{annotation_pass!r} is no pass; the passes are "
                + ", ".join(PASSES))
        if annotation_pass is not None \
                and not self.routing_of(annotation_pass):
            return Result.error(
                422, "pass_not_configured",
                f"no INCEpTION project is set up for the pass "
                f"{annotation_pass!r}")

        # The caller (CDLI framework) resolves the INCEpTION account
        # from the users table; the users file remains as a fallback
        # for direct callers and for export-time attribution.
        inception_user = inception_user or self.config.users.get(
            cdli_user)
        if not inception_user:
            return Result.error(
                404, "unknown_user",
                f"CDLI user {cdli_user!r} has no INCEpTION account "
                "linked; an administrator can set it under "
                "Admin > Users")

        self.ledger.remember_identity(cdli_user, inception_user)

        try:
            return self._annotate(canonical, numeric, cdli_user,
                                  inception_user, annotation_pass)
        except AccountUnknownToInception as err:
            log.info("INCEpTION has no account %s yet, for %s",
                     inception_user, canonical)
            return Result.error(
                404, "unknown_user",
                f"INCEpTION has no account {inception_user!r} yet; it is "
                "made at the first sign-in to INCEpTION with CDLI",
                detail=str(err))
        except TransportError as err:
            log.error("backend failure for %s: %s", canonical, err)
            return Result.error(
                502, "backend_error",
                f"a backend call failed for {canonical}; try again or "
                "contact the annotation team", detail=str(err))

    def _annotate(self, canonical: str, numeric: int,
                  cdli_user: str, inception_user: str,
                  annotation_pass: str | None = None) -> Result:
        routing = self.routing_of(annotation_pass)
        try:
            metadata = self.cdli.metadata(numeric)
        except ArtifactNotFound:
            return Result.error(404, "artifact_not_found",
                                f"{canonical} does not exist")

        project_name, matched = self.route(metadata, annotation_pass)
        if project_name is None and not languages_of(metadata):
            # no catalogue languages row; the ATF protocol line rules
            try:
                code = atf_language(self.cdli.atf(numeric))
            except (ArtifactNotFound, NoInscription, TransportError):
                code = None
            if code:
                # full code, then primary subtag (akk-x-oldbab -> akk)
                for key in dict.fromkeys([code, code.split("-")[0]]):
                    if key in routing:
                        project_name = routing[key]
                        matched = [key]
                        break
        if project_name is None:
            return Result.error(
                422, "unsupported_language",
                f"{canonical} has no language routed to an INCEpTION "
                "project")

        if annotation_pass is not None:
            open_elsewhere = [
                record for record in self.ledger.imports_of(canonical)
                if record.project != project_name
                and self.ledger.is_still_open(record)]
            if open_elsewhere:
                return Result.error(
                    409, "open_in_another_pass",
                    f"{canonical} is still open in INCEpTION for "
                    + (f"the pass {open_elsewhere[0].annotation_pass!r}"
                       if open_elsewhere[0].annotation_pass
                       else f"the project {open_elsewhere[0].project!r}")
                    + "; a text is in one pass at a time",
                    project=open_elsewhere[0].project,
                    annotation_pass=open_elsewhere[0].annotation_pass)

        existing = self.ledger.find(canonical, project_name)
        if existing:
            project = self.aero.find_project(existing.project)
            if project is None:
                log.warning("ledger has %s in %s but the project is "
                            "gone; re-importing", canonical,
                            existing.project)
            elif not self.ledger.is_still_open(existing):
                # the work begun there was delivered or held back: a
                # fresh copy of the text as it is on CDLI now replaces
                # the finished document
                self.aero.delete_document(project["id"],
                                          existing.document_id)
                log.info("%s in %s was delivered or held back since its "
                         "import; document %s gives way to a fresh copy",
                         canonical, existing.project,
                         existing.document_id)
            else:
                self.aero.ensure_annotator(project["id"], inception_user)
                return Result(200, {
                    "status": "existing",
                    "p_number": canonical,
                    "project": existing.project,
                    "document_id": existing.document_id,
                    "deep_link": self.aero.deep_link(
                        project, existing.document_id)})

        try:
            source, source_kind = fetch_source(self.cdli, canonical,
                                               numeric)
        except ArtifactNotFound:
            return Result.error(404, "artifact_not_found",
                                f"{canonical} does not exist")
        except NoInscription:
            return Result.error(
                409, "no_inscription",
                f"{canonical} has no transliteration; there is "
                "nothing to annotate yet")
        except cdli_conll.ConversionError as err:
            log.error("skeleton failed for %s:\n%s", canonical, err)
            return Result.error(
                422, "conversion_failed",
                f"the transliteration of {canonical} could not be "
                "tokenised; it needs fixing first",
                report=[f"line {i.line_no}: {i.message}"
                        for i in err.issues])
        if source_kind == "atf-skeleton":
            log.info("built ATF skeleton for %s", canonical)

        try:
            document = cdli_conll.parse(source, source=canonical)
            if annotation_pass == ROLES.name:
                self._show_the_roles_of_the_rules(
                    document, source, matched, canonical)
            payload = formats.render(
                document, self.config.document_format,
                webanno_tsv.SCHEMA_OF_THE_WORD_IN_PARTS
                if annotation_pass is not None
                else self.config.layer_schema)
        except cdli_conll.ConversionError as err:
            log.error("conversion failed for %s:\n%s", canonical, err)
            return Result.error(
                422, "conversion_failed",
                f"{canonical} could not be converted losslessly; the "
                "source annotation needs fixing first",
                report=[f"line {i.line_no}: {i.message}"
                        for i in err.issues])

        project = self.aero.find_project(project_name)
        if project is None:
            raise TransportError(
                f"routed project {project_name!r} does not exist in "
                "INCEpTION (routing table out of date?)")

        self.aero.ensure_annotator(project["id"], inception_user)

        doc_name = formats.document_name(canonical,
                                         self.config.document_format)
        doc = self.aero.find_document(project["id"], doc_name)
        status = "existing"
        if doc is None:
            doc = self.aero.import_document(
                project["id"], doc_name, payload,
                fmt=self.config.document_format)
            status = "imported"
            log.info("imported %s into %s as document %s (%s tokens)",
                     canonical, project_name, doc["id"],
                     len(document.tokens))
        else:
            log.warning(
                "INCEpTION already holds %s in %s but the ledger had "
                "no record of it; the base of its merge is the CDLI "
                "text of today", canonical, project_name)

        self.ledger.record(ImportRecord(
            p_number=canonical, project=project_name,
            document_id=str(doc["id"]),
            source_checksum=hashlib.sha256(
                source.encode("utf-8")).hexdigest(),
            cdli_user=cdli_user, inception_user=inception_user,
            imported_at=utcnow(), source_kind=source_kind,
            base_document=source,
            preannotated_document=cdli_conll.serialize(document),
            base_recorded_late=status == "existing",
            annotation_pass=annotation_pass,
            language_key=matched[0] if matched else None))

        return Result(201 if status == "imported" else 200, {
            "status": status,
            "p_number": canonical,
            "project": project_name,
            "pass": annotation_pass,
            "language": matched[0] if matched else None,
            "source": source_kind,
            "document_id": str(doc["id"]),
            "deep_link": self.aero.deep_link(project, doc["id"])})

    def _show_the_roles_of_the_rules(self, document, source: str,
                                     matched: list[str],
                                     canonical: str) -> None:
        """For the roles pass: what the site's rules give goes into
        the document sent, so the annotator sees it. When the site
        does not answer, the fields arrive empty."""
        try:
            roles_and_frames.show_what_the_rules_give(
                document,
                self.cdli.rules(source, matched[0] if matched else ""))
        except TransportError as err:
            log.warning("no roles from the rules for %s: %s",
                        canonical, err)

    # -- status for the CDLI-side button -----------------------------

    def text_status(self, p_number: str) -> Result:
        try:
            canonical, _ = normalize_p(p_number)
        except ValueError:
            return Result.error(400, "bad_p_number",
                                f"{p_number!r} is not a P-number")
        records = self.ledger.imports_of(canonical)
        if not records:
            return Result.error(404, "not_imported",
                                f"{canonical} is not under annotation")
        record = records[0]
        return Result(200, {
            "status": "imported",
            "p_number": record.p_number,
            "project": record.project,
            "document_id": record.document_id,
            "imported_at": record.imported_at,
            "cdli_user": record.cdli_user,
            "projects": [
                {"project": one.project,
                 "pass": one.annotation_pass,
                 "still_open": self.ledger.is_still_open(one),
                 "held": self._hold_of(one),
                 "document_id": one.document_id,
                 "imported_at": one.imported_at,
                 "cdli_user": one.cdli_user}
                for one in records]})

    def _hold_of(self, record: ImportRecord) -> dict | None:
        """Why the work begun at the import was held back, if it was."""
        submission = self.ledger.submission_since_the_import(record)
        if submission is None or submission.status != "parked":
            return None
        detail = json.loads(submission.detail or "{}")
        annotators = (detail.get("provenance") or {}).get("annotators") or []
        return {
            "code": detail.get("code"),
            "report": list(detail.get("report") or [])[:5],
            "held_at": submission.created_at,
            "finished_by": [annotator.get("cdli_user")
                            or annotator.get("inception_user")
                            for annotator in annotators],
        }
