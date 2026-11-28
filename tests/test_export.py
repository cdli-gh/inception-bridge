import dataclasses
import json
import logging
import sqlite3
import tempfile
import unittest
from pathlib import Path

from inception_bridge.export_service import ExportService
from inception_bridge.submitter import (DirectorySubmitter,
                                        GitHubSubmitter,
                                        SubmissionBundle)

from fakes import FakeGitHub
from test_service import make_service

logging.disable(logging.CRITICAL)


def webhook_payload(document_id, state="CURATION_FINISHED",
                    name="P100065.conllu", timestamp="1000"):
    return {
        "timestamp": timestamp,
        "projectId": 1,
        "projectName": "linguistic annotation Sumerian",
        "documentId": document_id,
        "documentName": name,
        "documentState": state,
    }


class ExportFlowFixture:
    document_format = "conllu"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name, document_format=self.document_format)
        self.outbox = Path(self.tmp.name) / "submissions"
        self.exports = ExportService(
            config=self.service.config, aero=self.service.aero,
            cdli=self.service.cdli, ledger=self.service.ledger,
            submitter=DirectorySubmitter(self.outbox))
        result = self.service.annotate("P100065", "epp")
        self.document_id = int(result.payload["document_id"])
        self.inception.annotators[self.document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]

    def payload(self, **kwargs):
        kwargs.setdefault(
            "name", "P100065."
            + ("tsv" if self.document_format == "ctsv3" else "conllu"))
        return webhook_payload(self.document_id, **kwargs)

    def curated_text(self):
        return self.inception.curated[self.document_id].decode("utf-8")

    def set_curated(self, text):
        self.inception.curated[self.document_id] = text.encode("utf-8")

class ExportFlowTests(ExportFlowFixture, unittest.TestCase):
    def test_clean_submission(self):
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.http_status, 201, result.payload)
        self.assertEqual(result.payload["status"], "submitted")
        bundle_dir = Path(result.payload["reference"])
        conll = (bundle_dir / "P100065.conll").read_text(
            encoding="utf-8")
        self.assertTrue(conll.startswith("#new_text=P100065\n"))
        provenance = json.loads(
            (bundle_dir / "provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(provenance["annotators"][0]["cdli_user"], "epp")
        self.assertFalse(provenance["source_drift"])
        subs = self.service.ledger.list_submissions()
        self.assertEqual([s.status for s in subs], ["submitted"])

    def test_annotator_linked_only_in_the_cdli_users_table_is_credited(self):
        self.service.annotate("P100065", "second-person",
                              inception_user="second-in-inception")
        self.inception.annotators[self.document_id] = [
            {"user": "second-in-inception", "state": "COMPLETE"}]
        result = self.exports.handle_webhook(self.payload())
        provenance = json.loads(
            (Path(result.payload["reference"]) / "provenance.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(provenance["annotators"][0]["cdli_user"],
                         "second-person")

    def test_annotation_changes_flow_through(self):
        # simulate a curator setting XPOS on the first token; the new
        # value keeps one label so the slot-count check passes
        curated = self.curated_text().replace(
            "\tNU\t", "\tNU-EDITED\t")
        self.set_curated(curated)
        result = self.exports.handle_webhook(
            self.payload())
        conll = (Path(result.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn("NU-EDITED", conll)

    def test_edited_slot_mismatch_is_parked(self):
        # NU.EDITED has two labels, 1(u)[ten] has one morpheme slot
        self.set_curated(self.curated_text().replace(
            "\tNU\t", "\tNU.EDITED\t"))
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "export_conversion_failed")
        self.assertTrue(any("slot" in line
                            for line in result.payload["report"]))

    def test_legacy_slot_mismatch_passes_untouched(self):
        # P100065 o.3.3 zal[pass]-a / NF.V.PT is a pre-existing corpus
        # mismatch; an export that does not touch it must submit
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)

    def test_duplicate_delivery_is_idempotent(self):
        first = self.exports.handle_webhook(
            self.payload())
        second = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(second.payload["status"], "duplicate")
        self.assertEqual(second.payload["event_key"],
                         first.payload["event_key"])
        self.assertEqual(len(self.service.ledger.list_submissions()), 1)

    def test_new_curation_timestamp_is_a_new_submission(self):
        self.exports.handle_webhook(
            self.payload(timestamp="1000"))
        result = self.exports.handle_webhook(
            self.payload(timestamp="2000"))
        self.assertEqual(result.payload["status"], "submitted")
        self.assertEqual(len(self.service.ledger.list_submissions()), 2)

    def test_non_trigger_state_ignored(self):
        result = self.exports.handle_webhook(webhook_payload(
            self.document_id, state="ANNOTATION_IN_PROGRESS"))
        self.assertEqual(result.payload["status"], "ignored")
        self.assertEqual(self.service.ledger.list_submissions(), [])

    def test_unknown_document_ignored(self):
        result = self.exports.handle_webhook(webhook_payload(
            999, name="P999999.conllu"))
        self.assertEqual(result.payload["status"], "ignored")

    def test_source_conflict_is_parked(self):
        # the transliteration changed under the annotators
        self.cdli.conll[100065] = self.cdli.conll[100065].replace(
            "1(u)\t", "2(u)\t", 1)
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"], "source_conflict")
        self.assertTrue(any("position" in line
                            for line in result.payload["report"]))
        parked = self.service.ledger.list_submissions("parked")
        self.assertEqual(len(parked), 1)
        self.assertFalse(self.outbox.exists())

    def test_segm_only_drift_submits_with_flag(self):
        # same tokenisation, annotation column changed on CDLI side
        self.cdli.conll[100065] = self.cdli.conll[100065].replace(
            "1(u)[ten]", "1(u)[10]", 1)
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        provenance = json.loads(
            (Path(result.payload["reference"]) / "provenance.json")
            .read_text(encoding="utf-8"))
        self.assertTrue(provenance["source_drift"])

    def test_broken_export_is_parked(self):
        self.set_curated(
            self.curated_text().replace("CdliId=", "Nothing="))
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "export_conversion_failed")

    def test_annotation_finished_uses_annotator_export(self):
        self.exports.config.webhook_triggers[
            "linguistic annotation Sumerian"] = ["ANNOTATION_FINISHED"]
        marked = self.curated_text().replace(
            "\tNU\t", "\tNU-BYANNOTATOR\t")
        self.inception.annotations[self.document_id] = marked.encode(
            "utf-8")
        payload = self.payload(state="ANNOTATION_FINISHED")
        payload["user"] = "epp-inception"
        result = self.exports.handle_webhook(payload)
        self.assertEqual(result.payload["status"], "submitted")
        conll = (Path(result.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn("NU-BYANNOTATOR", conll)


class MergeWithTheSiteTests(ExportFlowFixture, unittest.TestCase):
    """What the export does with a CDLI text that changed while the
    document was in INCEpTION."""

    def submitted(self, result):
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        bundle_dir = Path(result.payload["reference"])
        return (
            (bundle_dir / "P100065.conll").read_text(encoding="utf-8"),
            json.loads((bundle_dir / "provenance.json").read_text(
                encoding="utf-8")))

    def change_on_the_site(self, old, new):
        self.assertIn(old, self.cdli.conll[100065])
        self.cdli.conll[100065] = self.cdli.conll[100065].replace(
            old, new, 1)

    def test_site_change_and_inception_change_are_both_kept(self):
        self.set_curated(self.curated_text().replace(
            "\tNU\t", "\tNU-EDITED\t"))
        self.change_on_the_site("iti[month]", "itud[month]")
        conll, provenance = self.submitted(
            self.exports.handle_webhook(self.payload()))
        self.assertIn("o.1.1\t1(u)\t1(u)[ten]\tNU-EDITED\t", conll)
        self.assertIn("o.2.1\titi\titud[month]\tN\t", conll)
        self.assertTrue(provenance["source_drift"])
        self.assertEqual(
            provenance["merge"]["fields_taken_from_the_site"], 1)
        self.assertEqual(provenance["merge"]["conflicts"], [])

    def test_conflict_carries_the_inception_value_and_is_listed(self):
        self.set_curated(self.curated_text().replace(
            "\tNU\t", "\tNU-EDITED\t"))
        self.change_on_the_site("1(u)[ten]\tNU", "1(u)[ten]\tNUM")
        conll, provenance = self.submitted(
            self.exports.handle_webhook(self.payload()))
        self.assertIn("o.1.1\t1(u)\t1(u)[ten]\tNU-EDITED\t", conll)
        self.assertEqual(provenance["merge"]["conflicts"], [{
            "word": "o.1.1", "form": "1(u)",
            "field": "part_of_speech", "at_import": "NU",
            "inception": "NU-EDITED", "site": "NUM"}])

    def test_merged_annotation_that_fails_its_checks_is_parked(self):
        # INCEpTION changes a case; the site drops the morphemes of the
        # same word: each side is sound, their mixture is not
        self.set_curated(self.curated_text().replace(
            "N.GEN.ABS", "N.GEN.ERG"))
        self.change_on_the_site(
            "r.1.4\tlugal\tlugal[king][-ak][-ø]\tN.GEN.ABS",
            "r.1.4\tlugal\tlugal[king]\tN")
        result = self.exports.handle_webhook(self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "merged_annotation_fails_checks")
        self.assertTrue(any("r.1.4" in line and "slot" in line
                            for line in result.payload["report"]))
        self.assertFalse(self.outbox.exists())

    def test_word_added_on_the_site_parks_unless_allowed(self):
        self.change_on_the_site(
            "o.1.2\tgin2", "o.1.9\tx\t_\t_\t_\t_\t_\no.1.2\tgin2")
        result = self.exports.handle_webhook(self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"], "source_conflict")

        self.service.config.changed_words_merged_at_most = 1
        conll, provenance = self.submitted(
            self.exports.handle_webhook(self.payload(timestamp="2000")))
        self.assertIn("o.1.9\tx\t_", conll)
        self.assertEqual(
            provenance["merge"]["words_added_on_the_site"], ["o.1.9"])

    def test_second_click_keeps_the_base_of_the_first_import(self):
        record_before = self.service.ledger.find("P100065")
        self.change_on_the_site("iti[month]", "itud[month]")
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.payload["status"], "existing")
        record_after = self.service.ledger.find("P100065")
        self.assertEqual(record_after.source_checksum,
                         record_before.source_checksum)
        self.assertNotIn("itud[month]", record_after.base_document)
        self.assertFalse(record_after.base_recorded_late)

    def test_webhook_finds_the_import_of_its_own_project(self):
        record = self.service.ledger.find("P100065")
        self.service.ledger.record(dataclasses.replace(
            record, project="linguistic annotation Akkadian",
            document_id="999", imported_at="2999-01-01T00:00:00+00:00"))
        self.assertEqual(
            self.service.ledger.find("P100065").document_id, "999")
        self.submitted(self.exports.handle_webhook(self.payload()))

        payload_with_the_project_id_alone = self.payload(timestamp="2000")
        del payload_with_the_project_id_alone["projectName"]
        self.submitted(self.exports.handle_webhook(
            payload_with_the_project_id_alone))

        payload_without_a_project = self.payload(timestamp="3000")
        del payload_without_a_project["projectName"]
        del payload_without_a_project["projectId"]
        result = self.exports.handle_webhook(payload_without_a_project)
        self.assertEqual(result.payload["status"], "ignored")
        self.assertIn("several", result.payload["reason"])

    def test_webhook_naming_the_project_another_way_finds_the_import(self):
        self.inception.projects[0]["title"] = "Sumerian for people"
        payload = self.payload()
        payload["projectName"] = "Sumerian for people"
        del payload["projectId"]
        self.submitted(self.exports.handle_webhook(payload))

    def test_webhook_of_a_project_without_the_text_is_ignored(self):
        payload = self.payload()
        payload["projectId"] = 2
        payload["projectName"] = "linguistic annotation Akkadian"
        result = self.exports.handle_webhook(payload)
        self.assertEqual(result.payload["status"], "ignored")
        self.assertEqual(result.payload["reason"], "no import record")

    def test_import_recorded_without_a_copy_is_reconciled_as_before(self):
        with sqlite3.connect(self.service.config.ledger_file) as ledger:
            ledger.execute("UPDATE imports SET base_document = NULL,"
                           " preannotated_document = NULL")
        ledger.close()
        self.change_on_the_site("1(u)[ten]", "1(u)[10]")
        conll, provenance = self.submitted(
            self.exports.handle_webhook(self.payload()))
        self.assertIn("1(u)[ten]", conll)
        self.assertTrue(provenance["source_drift"])
        self.assertNotIn("merge", provenance)


class MessagesOfInception42Tests(ExportFlowFixture, unittest.TestCase):
    """Webhook messages with the fields INCEpTION 42.2 sends (read
    from its classes DocumentStateChangeMessage and
    AnnotationStateChangeMessage)."""

    def setUp(self):
        super().setUp()
        self.service.config.webhook_triggers = {
            "default": ["ANNOTATION_FINISHED"]}
        self.inception.annotations[self.document_id] = \
            self.inception.curated[self.document_id]
        self.inception.annotators[self.document_id] = [
            {"user": "epp-inception", "state": "COMPLETE",
             "timestamp": None}]

    def message_of_the_document(self, state="ANNOTATION_FINISHED"):
        return {"timestamp": 1764356400000, "projectId": 1,
                "projectName": "linguistic annotation Sumerian",
                "documentId": self.document_id,
                "documentName": "P100065.conllu",
                "documentPreviousState": "ANNOTATION_IN_PROGRESS",
                "documentState": state}

    def message_of_one_annotator(self, state="FINISHED"):
        return {"timestamp": 1764356400000, "projectId": 1,
                "projectName": "linguistic annotation Sumerian",
                "documentId": self.document_id,
                "documentName": "P100065.conllu",
                "user": "epp-inception",
                "annotationUser": "epp-inception",
                "annotationPreviousState": "IN_PROGRESS",
                "annotationState": state}

    def test_document_finished_by_its_one_annotator_is_exported(self):
        result = self.exports.handle_webhook(
            self.message_of_the_document())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        self.assertTrue(any(
            call.endswith(f"/documents/{self.document_id}"
                          "/annotations/epp-inception?format=conllu")
            for call in self.inception.calls))

    def test_document_finished_by_two_annotators_waits(self):
        self.inception.annotators[self.document_id].append(
            {"user": "second", "state": "COMPLETE", "timestamp": None})
        result = self.exports.handle_webhook(
            self.message_of_the_document())
        self.assertEqual(result.payload["status"], "ignored")
        self.assertIn("2 annotators", result.payload["reason"])

    def test_message_of_one_annotator_is_not_a_second_trigger(self):
        result = self.exports.handle_webhook(
            self.message_of_one_annotator())
        self.assertEqual(result.payload["status"], "ignored")
        self.assertEqual(result.payload["reason"], "ANNOTATOR_FINISHED")

    def test_message_of_one_annotator_can_be_the_trigger(self):
        self.service.config.webhook_triggers = {
            "default": ["ANNOTATOR_FINISHED"]}
        result = self.exports.handle_webhook(
            self.message_of_one_annotator())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)

    def test_annotator_still_at_work_triggers_nothing(self):
        result = self.exports.handle_webhook(
            self.message_of_one_annotator(state="IN_PROGRESS"))
        self.assertEqual(result.payload["status"], "ignored")


class TsvMergeWithTheSiteTests(MergeWithTheSiteTests):
    document_format = "ctsv3"


class TsvExportFlowTests(ExportFlowTests):
    """The whole export flow again, over the TSV transport."""

    document_format = "ctsv3"

    def test_broken_export_is_parked(self):
        # the row of the first token loses its last cell
        rows = self.curated_text().split("\n")
        first_token_row = next(
            index for index, row in enumerate(rows)
            if row.startswith("1-1\t"))
        rows[first_token_row] = "\t".join(
            rows[first_token_row].rstrip("\t").split("\t")[:-1])
        self.set_curated("\n".join(rows))
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "export_conversion_failed")

    def test_deleted_word_annotation_keeps_the_identity_of_the_word(self):
        self.set_curated(
            self.curated_text().replace("\to.1.1\t", "\t_\t"))
        result = self.exports.handle_webhook(self.payload())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        bundle_dir = Path(result.payload["reference"])
        conll = (bundle_dir / "P100065.conll").read_text(
            encoding="utf-8")
        self.assertIn("o.1.1\t1(u)\t_\t_\t", conll)
        provenance = json.loads(
            (bundle_dir / "provenance.json").read_text(encoding="utf-8"))
        self.assertIn("deleted", provenance["reader_notes"][0])
        self.assertEqual(
            {removed["word"] for removed
             in provenance["merge"]["values_removed_in_inception"]},
            {"o.1.1"})

    def test_edited_word_id_is_put_back(self):
        self.set_curated(
            self.curated_text().replace("\to.1.1\t", "\to.9.9\t"))
        result = self.exports.handle_webhook(self.payload())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        bundle_dir = Path(result.payload["reference"])
        conll = (bundle_dir / "P100065.conll").read_text(
            encoding="utf-8")
        self.assertIn("o.1.1\t1(u)\t1(u)[ten]\tNU\t", conll)
        self.assertNotIn("o.9.9", conll)
        provenance = json.loads(
            (bundle_dir / "provenance.json").read_text(encoding="utf-8"))
        self.assertIn("o.9.9", provenance["reader_notes"][0])

    def test_document_comments_restored_from_source(self):
        # TSV cannot carry document comments; a comment added on the
        # CDLI side after import must survive into the submission
        # (checksum drift with stable tokenisation, so it submits)
        comment = "# =P100065 comment kept on the CDLI side"
        self.cdli.conll[100065] = self.cdli.conll[100065].replace(
            "\no.1.1\t", f"\n{comment}\no.1.1\t", 1)
        result = self.exports.handle_webhook(
            self.payload())
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        conll = (Path(result.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn(comment, conll)

    @staticmethod
    def strip_dependency_layer(curated):
        # what an INCEpTION export of an arc-free CAS looks like: no
        # #T_RL header and no relation columns
        lines = []
        for line in curated.splitlines():
            if line.startswith("#T_RL="):
                continue
            if line and not line.startswith("#"):
                line = "\t".join(
                    line.rstrip("\t").split("\t")[:-3]) + "\t"
            lines.append(line)
        return "\n".join(lines) + "\n"

    def test_dependency_wipe_is_parked(self):
        # the source has arcs; an export that lost the whole layer
        # must not silently wipe HEAD/DEPREL
        self.set_curated(self.strip_dependency_layer(
            self.curated_text()))
        result = self.exports.handle_webhook(self.payload())
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "export_conversion_failed")
        self.assertTrue(any("dependency arc" in line
                            for line in result.payload["report"]))

    def test_arc_free_document_without_dependency_layer_submits(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        service, inception, _ = make_service(tmp.name,
                                             document_format="ctsv3")
        result = service.annotate("P115087", "epp")
        document_id = int(result.payload["document_id"])
        inception.annotators[document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]
        inception.curated[document_id] = self.strip_dependency_layer(
            inception.curated[document_id].decode("utf-8")
        ).encode("utf-8")
        exports = ExportService(
            config=service.config, aero=service.aero,
            cdli=service.cdli, ledger=service.ledger,
            submitter=DirectorySubmitter(Path(tmp.name) / "out"))
        result = exports.handle_webhook(
            webhook_payload(document_id, name="P115087.tsv"))
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)

    def test_conllu_documents_still_export_after_switchover(self):
        # a document imported before the ctsv3 switch keeps its
        # .conllu name; the export transport follows the extension
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        service, inception, _ = make_service(tmp.name,
                                             document_format="conllu")
        result = service.annotate("P100065", "epp")
        document_id = int(result.payload["document_id"])
        inception.annotators[document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]
        switched = dataclasses.replace(service.config,
                                       document_format="ctsv3")
        exports = ExportService(
            config=switched, aero=service.aero, cdli=service.cdli,
            ledger=service.ledger,
            submitter=DirectorySubmitter(Path(tmp.name) / "out"))
        result = exports.handle_webhook(
            webhook_payload(document_id, name="P100065.conllu"))
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)


class SyntaxRoundTripTests(unittest.TestCase):
    """Fully syntax-annotated texts through the whole TSV loop."""

    def loop(self, p_number, numeric, edit=None):
        from inception_bridge import cdli_conll
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        service, inception, cdli = make_service(tmp.name,
                                                document_format="ctsv3")
        source = (Path(__file__).parent / "data" / "golden" /
                  f"{p_number}_syntax.conll").read_text(encoding="utf-8")
        cdli.conll[numeric] = source
        result = service.annotate(p_number, "epp")
        document_id = int(result.payload["document_id"])
        inception.annotators[document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]
        if edit:
            inception.curated[document_id] = edit(
                inception.curated[document_id].decode("utf-8")
            ).encode("utf-8")
        exports = ExportService(
            config=service.config, aero=service.aero, cdli=service.cdli,
            ledger=service.ledger,
            submitter=DirectorySubmitter(Path(tmp.name) / "out"))
        result = exports.handle_webhook(
            webhook_payload(document_id, name=f"{p_number}.tsv"))
        self.assertEqual(result.payload["status"], "submitted",
                         result.payload)
        submitted = (Path(result.payload["reference"]) /
                     f"{p_number}.conll").read_text(encoding="utf-8")
        canonical = cdli_conll.serialize(
            cdli_conll.parse(source, source=p_number))
        return submitted, canonical

    def test_untouched_dependency_tree_survives_byte_identical(self):
        submitted, canonical = self.loop("P115087", 115087)
        self.assertEqual(submitted, canonical)

    def test_curator_syntax_edits_flow_through(self):
        def edit(curated):
            # retarget the obl arc of iti (2-1) from in-la2-e-a (5-1)
            # to the root (6-1), and soften nsubj:erg to nsubj
            curated = curated.replace("\tobl\tbasic\t5-1\t",
                                      "\tobl\tbasic\t6-1\t", 1)
            return curated.replace("nsubj:erg", "nsubj")
        submitted, canonical = self.loop("P100065", 100065, edit)
        changed = [(a, b) for a, b in zip(canonical.splitlines(),
                                          submitted.splitlines())
                   if a != b]
        self.assertEqual(
            [(a.split("\t")[0], b.split("\t")[4], b.split("\t")[5])
             for a, b in changed],
            [("o.2.1", "o.6.1", "obl"), ("o.4.1", "o.5.1", "nsubj")])
        self.assertIn("# syntax added", submitted)


class GitHubSubmitterTests(unittest.TestCase):
    def test_branch_commit_pull_request_sequence(self):
        github = FakeGitHub()
        submitter = GitHubSubmitter(
            repo="cdli-gh/data", token="tok",
            base_branch="master",
            api_url="https://api.github.test",
            transport=github)
        bundle = SubmissionBundle(
            event_key="deadbeef42", p_number="P100065",
            project="linguistic annotation Sumerian",
            cdli_conll="#new_text=P100065\n",
            provenance={"annotators": [{"cdli_user": "epp"}],
                        "import": {}, "event": {}})
        reference = submitter.submit(bundle)
        self.assertEqual(reference, "https://github.test/pr/7")
        methods = [(m, p.split("?")[0]) for m, p, _ in github.calls]
        self.assertEqual(methods, [
            ("GET", "/repos/cdli-gh/data/git/ref/heads/master"),
            ("POST", "/repos/cdli-gh/data/git/refs"),
            ("GET", "/repos/cdli-gh/data/contents/conll/P100065.conll"),
            ("PUT", "/repos/cdli-gh/data/contents/conll/P100065.conll"),
            ("POST", "/repos/cdli-gh/data/pulls"),
        ])
        ref_call = github.calls[1][2]
        self.assertEqual(ref_call["ref"],
                         "refs/heads/inception/P100065-deadbeef42")
        pull = github.calls[-1][2]
        self.assertIn("epp", pull["body"])
        self.assertEqual(pull["base"], "master")


if __name__ == "__main__":
    unittest.main()
