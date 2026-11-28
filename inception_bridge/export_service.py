"""The export path (plan Phase 4): webhook to submission.

INCEpTION posts DOCUMENT_STATE changes to POST /webhook. On a
triggering state (CURATION_FINISHED by default, ANNOTATION_FINISHED
configurable per project) the document is exported via AERO and
converted back to CDLI-CoNLL. It is then merged field by field with
the text as it is on CDLI now, against the copy the ledger took at
import (three_way_merge), the merged file is checked, and the result
is submitted with provenance. Conflicts between the two sides go to
the reviewer in the provenance; a text whose words changed on CDLI, a
conversion failure and a merged file that fails its checks are parked
in the submissions table with a report, never auto-submitted.
Deliveries are idempotent: the event key hashes document, state and
timestamp, so duplicate webhooks cannot produce duplicate submissions.

An import recorded by an older bridge has no copy of the text, only
its checksum. Such a document is reconciled as before: submitted as
exported, flagged ``source_drift`` when the CDLI text changed.
"""

from __future__ import annotations

import hashlib
import json
import logging

from . import (automated_line, cdli_conll, formats, roles_and_frames,
               segm, three_way_merge)
from .aero import AeroClient
from .cdli_api import (ArtifactNotFound, CdliClient, NoInscription,
                       normalize_p)
from .config import BridgeConfig
from .ledger import Ledger, SubmissionRecord, utcnow
from .passes import PASSES, ROLES
from .service import Result, fetch_source
from .submitter import DeliveryRefused, SubmissionBundle, Submitter
from .transport import TransportError

log = logging.getLogger("bridge.export")

STATE_OF_THE_DOCUMENT_ALL_ANNOTATORS_FINISHED = "ANNOTATION_FINISHED"
STATE_OF_ONE_ANNOTATOR_WHO_FINISHED = "ANNOTATOR_FINISHED"


class ExportService:
    def __init__(self, config: BridgeConfig, aero: AeroClient,
                 cdli: CdliClient, ledger: Ledger,
                 submitter: Submitter):
        self.config = config
        self.aero = aero
        self.cdli = cdli
        self.ledger = ledger
        self.submitter = submitter
        # The ledger remembers who asked under which INCEpTION name;
        # the users file is the fallback for attribution.
        self.cdli_user_of = {v: k for k, v in config.users.items()}

    # -- webhook entry point -----------------------------------------

    @staticmethod
    def state_of_the_message(payload: dict) -> str:
        """The state a webhook message tells of.

        INCEpTION 42.2 sends two kinds: on the topic DOCUMENT_STATE a
        message with ``documentState`` (ANNOTATION_FINISHED once every
        annotator has finished, CURATION_FINISHED), and on the topic
        ANNOTATION_STATE one with ``annotationState`` for one annotator
        (``annotationUser``). The second kind is named
        ANNOTATOR_FINISHED here, so a configuration chooses which of
        the two triggers the export and a finish is not sent twice.
        """
        state = str(payload.get("documentState")
                    or payload.get("state") or "")
        if state:
            return state
        state_of_one_annotator = str(
            payload.get("annotationState") or "").upper().replace("-", "_")
        if state_of_one_annotator in ("FINISHED", "COMPLETE"):
            return STATE_OF_ONE_ANNOTATOR_WHO_FINISHED
        return state_of_one_annotator and \
            f"ANNOTATOR_{state_of_one_annotator}"

    def handle_webhook(self, payload: dict) -> Result:
        state = self.state_of_the_message(payload)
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

        imports_of_the_text = self.ledger.imports_of(canonical)
        project_id_of_the_webhook = str(payload.get("projectId", ""))
        if project_id_of_the_webhook or project_name:
            record = self._import_into_the_project_of_the_webhook(
                imports_of_the_text, project_id_of_the_webhook,
                project_name)
        elif len(imports_of_the_text) > 1:
            log.warning("webhook for %s names no project and the text "
                        "is in %s projects; ignored", canonical,
                        len(imports_of_the_text))
            return Result(200, {
                "status": "ignored",
                "reason": "the webhook names no project and the text "
                          "is in several"})
        else:
            record = imports_of_the_text[0] \
                if imports_of_the_text else None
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

        # The transport follows the document's own extension, so
        # documents imported before a document_format switch keep
        # exporting on the format they were imported with.
        document_name = str(payload.get("documentName")
                            or payload.get("document") or "")
        extension = document_name.rsplit(".", 1)[-1]
        transport = {"conllu": formats.CONLLU,
                     "tsv": formats.TSV}.get(
            extension, self.config.document_format)

        annotator = str(payload.get("annotationUser")
                        or payload.get("user")
                        or payload.get("annotator") or "")
        if state in (STATE_OF_THE_DOCUMENT_ALL_ANNOTATORS_FINISHED,
                     STATE_OF_ONE_ANNOTATOR_WHO_FINISHED):
            if not annotator:
                # the message of the document names nobody: with one
                # annotator, that person's work is the result
                finished = self._annotators_who_finished(
                    project["id"], document_id)
                if len(finished) != 1:
                    return Result(200, {
                        "status": "ignored",
                        "reason": f"{len(finished)} annotators have "
                                  "finished this document; the export "
                                  "of one annotator's work needs "
                                  "exactly one, otherwise the curation "
                                  "is awaited"})
                annotator = finished[0]
            exported = self.aero.export_annotation(
                project["id"], document_id, annotator, fmt=transport)
        else:
            exported = self.aero.export_curation(
                project["id"], document_id, fmt=transport)

        provenance = self._provenance(project, document_id, record,
                                      payload, state)

        base_doc, sent_doc = self._copies_taken_at_import(record)
        try:
            document = formats.parse_export(
                exported, transport, text_id=canonical,
                source=canonical,
                words_as_sent=None if sent_doc is None else [
                    (token.cdli_id, token.form)
                    for token in sent_doc.tokens])
        except cdli_conll.ConversionError as err:
            return self._park(event_key, canonical, record, document_id,
                              "export_conversion_failed",
                              [f"line {i.line_no}: {i.message}"
                               for i in err.issues], provenance)
        if record.annotation_pass == ROLES.name and base_doc is not None:
            notes_on_roles = roles_and_frames.keep_the_readings_to_store(
                document, sent_doc, base_doc,
                lambda: self.cdli.rules(cdli_conll.serialize(document),
                                        record.language_key or ""))
            if notes_on_roles:
                provenance["roles_and_frames"] = notes_on_roles
        if document.reader_notes:
            provenance["reader_notes"] = list(document.reader_notes)

        current, current_doc, fetch_conflicts = self._current_source(
            canonical, numeric)
        if fetch_conflicts:
            return self._park(event_key, canonical, record, document_id,
                              "source_conflict", fetch_conflicts,
                              provenance)
        source_changed_since_import = hashlib.sha256(
            current.encode("utf-8")).hexdigest() != record.source_checksum

        if transport == formats.TSV:
            source_has_arcs = any(t.head != "_"
                                  for t in current_doc.tokens)
            export_has_arcs = any(t.head != "_"
                                  for t in document.tokens)
            if source_has_arcs and not export_has_arcs:
                return self._park(
                    event_key, canonical, record, document_id,
                    "export_conversion_failed",
                    ["every dependency arc vanished from the export "
                     "although the CDLI source has some; refusing to "
                     "wipe HEAD/DEPREL (was the Dependency layer "
                     "removed from the project? see docs/LAYERS.md)"],
                    provenance)

        slot_issues = segm.validate_slots(
            document, baseline=self._annotation_baseline(
                current_doc if sent_doc is None else sent_doc))
        if slot_issues:
            report = [issue.message for issue in slot_issues]
            if source_changed_since_import:
                report.append(
                    "note: the CDLI source changed since import, so "
                    "some mismatches may come from upstream edits "
                    "rather than annotation")
            return self._park(event_key, canonical, record, document_id,
                              "export_conversion_failed", report,
                              provenance)

        if base_doc is None:
            # Document-level comments do not travel through INCEpTION;
            # restore them from the current source of record.
            if not document.extra_comments and current_doc is not None:
                document.extra_comments = list(
                    current_doc.extra_comments)
            candidate = cdli_conll.serialize(document)
            conflicts = self._reconcile(record, document, current,
                                        current_doc, provenance)
            if conflicts:
                return self._park(event_key, canonical, record,
                                  document_id, "source_conflict",
                                  conflicts, provenance)
        else:
            parked, candidate = self._merged_with_the_site(
                event_key, canonical, record, document_id, base_doc,
                document, current_doc, source_changed_since_import,
                provenance)
            if parked is not None:
                return parked

        bundle = SubmissionBundle(
            event_key=event_key, p_number=canonical,
            project=record.project, cdli_conll=candidate,
            provenance=provenance)
        try:
            reference = self.submitter.submit(bundle)
        except DeliveryRefused as refusal:
            return self._park(
                event_key, canonical, record, document_id,
                "delivery_refused",
                [f"CDLI refused the delivery ({refusal.code}): "
                 f"{refusal.message}"], provenance)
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

    def _import_into_the_project_of_the_webhook(
            self, imports_of_the_text, project_id_of_the_webhook: str,
            project_name_of_the_webhook: str):
        """The import record whose project is the one the webhook
        speaks of. The ledger knows a project by its routing value, the
        webhook by its ID and one of its names, so both are resolved
        through INCEpTION's own list of projects."""
        for record in imports_of_the_text:
            if project_name_of_the_webhook \
                    and record.project == project_name_of_the_webhook:
                return record
        for record in imports_of_the_text:
            try:
                project = self.aero.find_project(record.project)
            except TransportError:
                project = None
            if project is None:
                continue
            if project_id_of_the_webhook \
                    and str(project.get("id")) == project_id_of_the_webhook:
                return record
            if project_name_of_the_webhook \
                    and project_name_of_the_webhook.lower() \
                    in self.aero.names_of_the_project(project):
                return record
        return None

    def _annotators_who_finished(self, project_id,
                                 document_id) -> list[str]:
        finished: list[str] = []
        for entry in self.aero.list_annotations(project_id, document_id):
            state = str(entry.get("state") or "").upper().replace("-", "_")
            user = str(entry.get("user") or entry.get("subject") or "")
            if user and state in ("COMPLETE", "FINISHED"):
                finished.append(user)
        return finished

    def _copies_taken_at_import(self, record):
        """(base, as sent) Documents of the ledger record, or
        (None, None) for an import recorded without them."""
        if record.base_document is None:
            return None, None
        try:
            base_doc = cdli_conll.parse(record.base_document,
                                        source=record.p_number)
            sent_doc = cdli_conll.parse(
                record.preannotated_document or record.base_document,
                source=record.p_number)
        except cdli_conll.ConversionError as err:
            log.error("the ledger copy of %s no longer parses: %s",
                      record.p_number, err)
            return None, None
        return base_doc, sent_doc

    def _merged_with_the_site(self, event_key, canonical, record,
                              document_id, base_doc, document,
                              current_doc, source_changed_since_import,
                              provenance):
        """(parked Result, None) or (None, the CDLI-CoNLL to submit)."""
        annotation_pass = PASSES.get(record.annotation_pass or "")
        outcome = three_way_merge.merge(
            base_doc, document, current_doc,
            fields_read_back=None if annotation_pass is None
            else annotation_pass.fields_read_back,
            relations_read_back=None if annotation_pass is None
            else annotation_pass.relations_read_back)
        if outcome.words_not_as_sent:
            return self._park(
                event_key, canonical, record, document_id,
                "export_conversion_failed",
                ["the export does not hold the words that were sent "
                 "to INCEpTION:"]
                + [f"  {line}" for line in outcome.words_not_as_sent],
                provenance), None

        provenance["source_drift"] = source_changed_since_import
        provenance["base_recorded_late"] = record.base_recorded_late
        provenance["merge"] = outcome.summary()
        provenance["pass"] = record.annotation_pass

        limit = self.config.changed_words_merged_at_most
        if outcome.words_changed_on_the_site > limit:
            return self._park(
                event_key, canonical, record, document_id,
                "source_conflict",
                self._report_of_the_changed_words(base_doc, current_doc,
                                                  outcome, limit),
                provenance), None

        merged = outcome.document
        if annotation_pass is not None:
            merged.extra_comments = \
                automated_line.comments_after_a_checked_pass(
                    merged.extra_comments,
                    annotation_pass.names_on_the_automated_line)
        problems = [
            issue.message for issue in segm.validate_slots(
                merged, baseline=self._annotation_baseline(current_doc))]
        problems_already_on_cdli = set(
            three_way_merge.problems_of_the_tree(current_doc))
        problems += [
            problem
            for problem in three_way_merge.problems_of_the_tree(merged)
            if problem not in problems_already_on_cdli]
        if problems:
            return self._park(
                event_key, canonical, record, document_id,
                "merged_annotation_fails_checks",
                ["the annotation merged from INCEpTION and CDLI fails "
                 "its checks:"] + [f"  {line}" for line in problems],
                provenance), None

        if outcome.conflicts:
            log.info("%s: %s conflict(s) between INCEpTION and CDLI "
                     "listed for the reviewer", canonical,
                     len(outcome.conflicts))
        return None, cdli_conll.serialize(merged)

    @staticmethod
    def _report_of_the_changed_words(base_doc, current_doc, outcome,
                                     limit) -> list[str]:
        report = [
            "the transliteration changed since import: "
            f"{outcome.words_changed_on_the_site} word(s) added, "
            "removed or read differently on CDLI, and the bridge "
            f"merges at most {limit}:"]
        at_import = [(t.cdli_id, t.form) for t in base_doc.tokens]
        now = [(t.cdli_id, t.form) for t in current_doc.tokens]
        for position in range(max(len(at_import), len(now))):
            before = at_import[position] \
                if position < len(at_import) else None
            after = now[position] if position < len(now) else None
            if before != after:
                report.append(f"  position {position + 1}: at import "
                              f"{before}, current {after}")
            if len(report) > 10:
                report.append("  ...")
                break
        for lost in outcome.lost_work:
            report.append(f"  work in INCEpTION on {lost.cdli_id} "
                          f"{lost.form} ({lost.reason}): "
                          f"{lost.inception_row}")
        return report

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
                    "cdli_user": self.ledger.cdli_user_of(user)
                    or self.cdli_user_of.get(user),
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

    def _current_source(self, canonical, numeric):
        """(text, Document, conflicts) for the current CDLI source.

        A vanished or unparseable source is a conflict; the document
        parks rather than submitting over it.
        """
        try:
            current, _ = fetch_source(self.cdli, canonical, numeric)
        except (ArtifactNotFound, NoInscription):
            return None, None, [
                f"{canonical} no longer has an inscription on CDLI"]
        except cdli_conll.ConversionError as err:
            return None, None, [
                f"current CDLI source no longer converts: {err}"]
        try:
            current_doc = cdli_conll.parse(current, source=canonical)
        except cdli_conll.ConversionError as err:
            return None, None, [
                f"current CDLI source no longer parses: {err}"]
        return current, current_doc, []

    @staticmethod
    def _annotation_baseline(current_doc) -> dict | None:
        """cdli_id -> (segm, xpos) of the current source, so the slot
        check only gates annotations the round trip actually changed
        (legacy mismatches pass through untouched, see the corpus
        numbers in docs/CONVENTIONS.md)."""
        if current_doc is None:
            return None
        return {token.cdli_id: (token.segm, token.xpos)
                for token in current_doc.tokens}

    def _reconcile(self, record, document, current, current_doc,
                   provenance) -> list[str]:
        """Compare against the current CDLI source; [] means clean.

        Checksum unchanged: clean. Changed but same tokenisation
        (word IDs + forms): clean, flagged as drift for reviewers.
        Different tokenisation: conflict, parked.
        """
        checksum = hashlib.sha256(current.encode("utf-8")).hexdigest()
        if checksum == record.source_checksum:
            return []

        ours = [(t.cdli_id, t.form) for t in document.tokens]
        theirs = [(t.cdli_id, t.form) for t in current_doc.tokens]
        if ours == theirs:
            provenance["source_drift"] = True
            log.info("source drift for %s with stable tokenisation",
                     record.p_number)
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
