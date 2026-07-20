"""The export path (plan Phase 4): webhook to submission.

INCEpTION posts DOCUMENT_STATE changes to POST /webhook. On a
triggering state (CURATION_FINISHED by default, ANNOTATION_FINISHED
configurable per project) the curated document is exported via AERO,
converted back to CDLI-CoNLL, reconciled against the current CDLI
source, and submitted with provenance. Conflicts and conversion
failures are parked in the submissions table with a report, never
auto-submitted. Deliveries are idempotent: the event key hashes
document, state and timestamp, so duplicate webhooks cannot produce
duplicate submissions.
"""

from __future__ import annotations

import hashlib
import json
import logging

from . import cdli_conll, convert
from .aero import AeroClient
from .cdli_api import (ArtifactNotFound, CdliClient, NoInscription,
                       normalize_p)
from .config import BridgeConfig
from .ledger import Ledger, SubmissionRecord, utcnow
from .service import Result, fetch_source
from .submitter import SubmissionBundle, Submitter
from .transport import TransportError

log = logging.getLogger("bridge.export")


class ExportService:
    def __init__(self, config: BridgeConfig, aero: AeroClient,
                 cdli: CdliClient, ledger: Ledger,
                 submitter: Submitter):
        self.config = config
        self.aero = aero
        self.cdli = cdli
        self.ledger = ledger
        self.submitter = submitter
        # reverse identity map for attribution
        self.cdli_user_of = {v: k for k, v in config.users.items()}

    # -- webhook entry point -----------------------------------------

    def handle_webhook(self, payload: dict) -> Result:
        state = str(payload.get("documentState")
                    or payload.get("state") or "")
        document_name = str(payload.get("documentName")
                            or payload.get("document") or "")
        project_name = str(payload.get("projectName")
                           or payload.get("project") or "")
        if not state or not document_name:
            return Result.error(
                400, "bad_webhook",
                "payload lacks documentState/documentName")

        triggers = self.config.webhook_triggers.get(
            project_name, self.config.webhook_triggers.get(
                "default", ["CURATION_FINISHED"]))
        if state not in triggers:
            return Result(200, {"status": "ignored", "reason": state})

        try:
            canonical, numeric = normalize_p(
                document_name.split(".", 1)[0])
        except ValueError:
            log.info("webhook for non-bridge document %r ignored",
                     document_name)
            return Result(200, {"status": "ignored",
                                "reason": "not a bridge document"})

        record = self.ledger.find(canonical)
        if record is None:
            log.warning("webhook for %s but no import record; ignored",
                        canonical)
            return Result(200, {"status": "ignored",
                                "reason": "no import record"})

        event_key = hashlib.sha256(json.dumps([
            str(payload.get("projectId", "")),
            str(payload.get("documentId", record.document_id)),
            state, str(payload.get("timestamp", "")),
        ]).encode("utf-8")).hexdigest()[:20]
        if self.ledger.find_submission(event_key):
            return Result(200, {"status": "duplicate",
                                "event_key": event_key})

        try:
            return self._export(canonical, numeric, record, payload,
                                state, event_key)
        except TransportError as err:
            log.error("export failed for %s: %s", canonical, err)
            return Result.error(
                502, "backend_error",
                f"export failed for {canonical}", detail=str(err))

    # -- the flow ----------------------------------------------------

    def _export(self, canonical, numeric, record, payload, state,
                event_key) -> Result:
        project = self.aero.find_project(record.project)
        if project is None:
            raise TransportError(
                f"project {record.project!r} vanished from INCEpTION")
        document_id = payload.get("documentId", record.document_id)

        annotator = str(payload.get("user")
                        or payload.get("annotator") or "")
        if state == "ANNOTATION_FINISHED" and annotator:
            conllu = self.aero.export_annotation(
                project["id"], document_id, annotator,
                fmt=self.config.document_format)
        else:
            conllu = self.aero.export_curation(
                project["id"], document_id,
                fmt=self.config.document_format)

        provenance = self._provenance(project, document_id, record,
                                      payload, state)

        try:
            document = convert.from_conllu(conllu, source=canonical)
            candidate = cdli_conll.serialize(document)
        except cdli_conll.ConversionError as err:
            return self._park(event_key, canonical, record, document_id,
                              "export_conversion_failed",
                              [f"line {i.line_no}: {i.message}"
                               for i in err.issues], provenance)

        conflicts = self._reconcile(canonical, numeric, record,
                                    document, provenance)
        if conflicts:
            return self._park(event_key, canonical, record, document_id,
                              "source_conflict", conflicts, provenance)

        bundle = SubmissionBundle(
            event_key=event_key, p_number=canonical,
            project=record.project, cdli_conll=candidate,
            provenance=provenance)
        reference = self.submitter.submit(bundle)
        self.ledger.record_submission(SubmissionRecord(
            event_key=event_key, p_number=canonical,
            project=record.project, document_id=str(document_id),
            status="submitted", reference=reference,
            detail=json.dumps(provenance, sort_keys=True),
            created_at=utcnow()))
        log.info("submitted %s (%s): %s", canonical, event_key,
                 reference)
        return Result(201, {"status": "submitted",
                            "p_number": canonical,
                            "event_key": event_key,
                            "reference": reference})

    # -- helpers -----------------------------------------------------

    def _provenance(self, project, document_id, record, payload,
                    state) -> dict:
        annotators = []
        try:
            for entry in self.aero.list_annotations(project["id"],
                                                    document_id):
                user = str(entry.get("user") or entry.get("subject")
                           or "")
                if not user:
                    continue
                annotators.append({
                    "inception_user": user,
                    "cdli_user": self.cdli_user_of.get(user),
                    "state": entry.get("state"),
                })
        except TransportError as err:
            log.warning("annotator list unavailable: %s", err)
        return {
            "p_number": record.p_number,
            "project": record.project,
            "document_id": str(document_id),
            "import": {
                "imported_at": record.imported_at,
                "source_checksum": record.source_checksum,
                "source_kind": record.source_kind,
                "cdli_user": record.cdli_user,
            },
            "event": {
                "state": state,
                "timestamp": str(payload.get("timestamp", "")),
                "user": str(payload.get("user", "")),
            },
            "annotators": annotators,
            "source_drift": False,
        }

    def _reconcile(self, canonical, numeric, record, document,
                   provenance) -> list[str]:
        """Compare against the current CDLI source; [] means clean.

        Checksum unchanged: clean. Changed but same tokenisation
        (word IDs + forms): clean, flagged as drift for reviewers.
        Different tokenisation or vanished source: conflict, parked.
        """
        try:
            current, _ = fetch_source(self.cdli, canonical, numeric)
        except (ArtifactNotFound, NoInscription):
            return [f"{canonical} no longer has an inscription on CDLI"]
        except cdli_conll.ConversionError as err:
            return [f"current CDLI source no longer converts: {err}"]

        checksum = hashlib.sha256(current.encode("utf-8")).hexdigest()
        if checksum == record.source_checksum:
            return []

        current_doc = cdli_conll.parse(current, source=canonical)
        ours = [(t.cdli_id, t.form) for t in document.tokens]
        theirs = [(t.cdli_id, t.form) for t in current_doc.tokens]
        if ours == theirs:
            provenance["source_drift"] = True
            log.info("source drift for %s with stable tokenisation",
                     canonical)
            return []

        conflicts = [
            "the transliteration changed since import and the "
            "tokenisation no longer matches:"]
        for i in range(max(len(ours), len(theirs))):
            a = ours[i] if i < len(ours) else None
            b = theirs[i] if i < len(theirs) else None
            if a != b:
                conflicts.append(
                    f"  position {i + 1}: annotated {a}, current {b}")
            if len(conflicts) > 10:
                conflicts.append("  ...")
                break
        return conflicts

    def _park(self, event_key, canonical, record, document_id, code,
              report, provenance) -> Result:
        detail = {"code": code, "report": report,
                  "provenance": provenance}
        self.ledger.record_submission(SubmissionRecord(
            event_key=event_key, p_number=canonical,
            project=record.project, document_id=str(document_id),
            status="parked", reference="",
            detail=json.dumps(detail, sort_keys=True),
            created_at=utcnow()))
        log.warning("parked %s (%s): %s", canonical, code,
                    "; ".join(report[:3]))
        return Result(200, {"status": "parked", "p_number": canonical,
                            "event_key": event_key, "code": code,
                            "report": report})

    # -- monitoring --------------------------------------------------

    def submissions(self, status: str | None = None) -> Result:
        rows = [{
            "event_key": r.event_key, "p_number": r.p_number,
            "project": r.project, "status": r.status,
            "reference": r.reference, "created_at": r.created_at,
        } for r in self.ledger.list_submissions(status)]
        return Result(200, {"submissions": rows})
