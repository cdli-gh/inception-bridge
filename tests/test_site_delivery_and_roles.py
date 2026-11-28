import json
import logging
import tempfile
import unittest
from pathlib import Path

from inception_bridge import cdli_conll, roles_and_frames
from inception_bridge.cdli_api import CdliClient
from inception_bridge.export_service import ExportService
from inception_bridge.submitter import CdliSubmitter, DirectorySubmitter

from test_service import make_service
from test_three_way_merge import TEXT_AT_IMPORT, changed, document, row_of

logging.disable(logging.CRITICAL)

ROLES_PROJECT = "linguistic annotation Sumerian"
RECEIVER_BY_THE_RULES = [{"word": "o.4.2", "role": "giver", "frame": None,
                          "triggered_by": "o.1.4"}]


class RolesBetweenTheRulesAndInceptionTests(unittest.TestCase):
    def test_rules_are_shown_where_nothing_is_stored(self):
        text = document(changed(
            TEXT_AT_IMPORT,
            ("iti[month]\tN\t_\t_\t_", "iti[month]\tN\t_\t_\tRole=none")))
        roles_and_frames.show_what_the_rules_give(text, [
            {"word": "o.4.2", "role": "giver", "frame": None},
            {"word": "r.2.1", "role": None, "frame": "RECEIVE"},
            {"word": "r.3.1", "role": "theme", "frame": None}])
        self.assertTrue(row_of(text, "o.4.2").endswith("\tRole=giver"))
        self.assertTrue(row_of(text, "r.2.1").endswith("\tFrame=RECEIVE"))
        self.assertTrue(row_of(text, "r.3.1").endswith("\tRole=none"))

    def kept(self, exported_misc, sent_misc="Role=giver", base_misc="_",
             rules=RECEIVER_BY_THE_RULES):
        def text_with(misc):
            return document(changed(
                TEXT_AT_IMPORT,
                ("Abbasaga[1]-ta\tPN.ABL\t_\t_\t_",
                 f"Abbasaga[1]-ta\tPN.ABL\t_\t_\t{misc}")))
        exported = text_with(exported_misc)
        calls = []

        def rules_asked():
            calls.append(1)
            return rules
        notes = roles_and_frames.keep_the_readings_to_store(
            exported, text_with(sent_misc), text_with(base_misc),
            rules_asked)
        return row_of(exported, "o.4.2").rsplit("\t", 1)[1], notes, calls

    def test_role_left_as_shown_is_not_stored(self):
        misc, notes, calls = self.kept("Role=giver")
        self.assertEqual(misc, "_")
        self.assertEqual((notes, calls), ([], []))

    def test_role_changed_to_another_is_stored(self):
        misc, notes, calls = self.kept("Role=conveyor")
        self.assertEqual(misc, "Role=conveyor")
        self.assertEqual(len(calls), 1)
        self.assertIn("stored", notes[0])

    def test_role_refused_is_stored_as_none(self):
        self.assertEqual(self.kept("Role=none")[0], "Role=none")

    def test_role_changed_to_what_the_rules_now_give_is_not_stored(self):
        misc, notes, _ = self.kept(
            "Role=receiver",
            rules=[{"word": "o.4.2", "role": "receiver", "frame": None}])
        self.assertEqual(misc, "_")
        self.assertIn("nothing is stored", notes[0])

    def test_role_emptied_leaves_the_rules_to_decide(self):
        misc, _, calls = self.kept("_", sent_misc="Role=conveyor",
                                   base_misc="Role=conveyor")
        self.assertEqual(misc, "_")
        self.assertEqual(calls, [])

    def test_reading_stored_earlier_and_left_alone_stays(self):
        misc, _, _ = self.kept("Role=conveyor", sent_misc="Role=conveyor",
                               base_misc="Role=conveyor")
        self.assertEqual(misc, "Role=conveyor")

    def test_other_misc_items_are_kept(self):
        misc, _, _ = self.kept("SentB=Y|Role=giver",
                               sent_misc="SentB=Y|Role=giver",
                               base_misc="SentB=Y")
        self.assertEqual(misc, "SentB=Y")


class FlowWithTheSiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name, document_format="ctsv3")
        self.service.config.routing_of_the_passes = {
            "roles": {"sux": ROLES_PROJECT, "sumerian": ROLES_PROJECT},
            "words": {"sux": ROLES_PROJECT, "sumerian": ROLES_PROJECT}}
        self.site = CdliClient("http://cdli.test", transport=self.cdli,
                               api_key="sesame")
        self.exports = ExportService(
            config=self.service.config, aero=self.service.aero,
            cdli=self.service.cdli, ledger=self.service.ledger,
            submitter=CdliSubmitter(self.site))

    def webhook(self, document_id, timestamp="1000"):
        return {"timestamp": timestamp, "projectId": 1,
                "documentId": document_id, "documentName": "P100065.tsv",
                "documentState": "CURATION_FINISHED"}

    def sent_for(self, annotation_pass):
        result = self.service.annotate("P100065", "epp",
                                       annotation_pass=annotation_pass)
        self.assertEqual(result.payload["status"], "imported",
                         result.payload)
        return int(result.payload["document_id"])

    def test_delivery_carries_what_the_site_asks_for(self):
        document_id = self.sent_for("words")
        self.inception.annotators[document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]
        exported = self.inception.curated[document_id].decode("utf-8")
        self.inception.curated[document_id] = exported.replace(
            "\tNU\t", "\tNUM\t").encode("utf-8")
        answer = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(answer.payload["status"], "submitted",
                         answer.payload)
        self.assertEqual(answer.payload["reference"],
                         "http://cdli.test/update-events/7")
        delivery = self.cdli.deliveries[0]
        self.assertEqual(delivery["key"], "sesame")
        body = delivery["body"]
        self.assertEqual(body["p_number"], "P100065")
        self.assertEqual(body["pass"], "words")
        self.assertEqual(body["event_key"], answer.payload["event_key"])
        self.assertIn("1(u)[ten]\tNUM\t", body["annotation"])
        self.assertEqual(body["annotators"], [
            {"cdli_user": "epp", "inception_user": "epp-inception"}])
        self.assertEqual(
            body["provenance"]["merge"]["fields_taken_from_inception"], 3)

    def test_refusal_of_the_site_parks_the_text(self):
        document_id = self.sent_for("words")
        self.cdli.answer_to_a_delivery = (422, {
            "status": "error",
            "code": "annotator_without_author_record",
            "message": "epp has no author record"})
        answer = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(answer.payload["status"], "parked")
        self.assertEqual(answer.payload["code"], "delivery_refused")
        self.assertIn("annotator_without_author_record",
                      answer.payload["report"][0])

    def test_site_that_does_not_answer_is_tried_again_later(self):
        document_id = self.sent_for("words")
        self.cdli.answer_to_a_delivery = (500, {})
        answer = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(answer.http_status, 502)
        self.assertEqual(self.service.ledger.list_submissions(), [])
        self.cdli.answer_to_a_delivery = (201, {
            "status": "submitted", "url": "http://cdli.test/u/8"})
        again = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(again.payload["status"], "submitted")

    def test_unchanged_annotation_is_no_update(self):
        document_id = self.sent_for("words")
        self.cdli.answer_to_a_delivery = (200, {"status": "unchanged"})
        answer = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(answer.payload["reference"], "unchanged")

    def test_roles_pass_shows_the_rules_and_stores_what_differs(self):
        self.cdli.words_of_the_rules = [
            {"word": "o.4.1", "role": "receiver", "frame": None,
             "triggered_by": "o.5.1"},
            {"word": "r.4.2", "role": "witness", "frame": None,
             "triggered_by": "r.4.1"}]
        document_id = self.sent_for("roles")
        self.assertEqual(self.cdli.rules_requests[0]["language"],
                         "sumerian")
        sent = self.inception.curated[document_id].decode("utf-8")
        self.assertIn("\treceiver\tfalse\t", sent)
        record = self.service.ledger.find("P100065", ROLES_PROJECT)
        self.assertIn("Role=receiver", record.preannotated_document)
        self.assertNotIn("Role=", record.base_document)
        self.assertEqual(record.language_key, "sumerian")

        self.inception.curated[document_id] = sent.replace(
            "\twitness\tfalse\t", "\tconveyor\tfalse\t").encode("utf-8")
        answer = self.exports.handle_webhook(self.webhook(document_id))
        self.assertEqual(answer.payload["status"], "submitted",
                         answer.payload)
        submitted = cdli_conll.parse(
            self.cdli.deliveries[0]["body"]["annotation"])
        rows = {token.cdli_id: token.row() for token in submitted.tokens}
        self.assertTrue(rows["o.4.1"].endswith("\t_"))
        self.assertTrue(rows["r.4.2"].endswith("\tRole=conveyor"))
        self.assertEqual(len(self.cdli.rules_requests), 2)
        self.assertIn(
            "stored", self.cdli.deliveries[0]["body"]["provenance"][
                "roles_and_frames"][0])

    def test_roles_pass_without_an_answer_of_the_rules_sends_none(self):
        self.cdli.rules_status = 503
        document_id = self.sent_for("roles")
        sent = self.inception.curated[document_id].decode("utf-8")
        self.assertNotIn("receiver", sent)


class DirectoryDeliveryStillWorksTests(unittest.TestCase):
    def test_roles_pass_into_a_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, inception, cdli = make_service(
                tmp, document_format="ctsv3")
            service.config.routing_of_the_passes = {
                "roles": {"sux": ROLES_PROJECT}}
            cdli.words_of_the_rules = [
                {"word": "o.4.1", "role": "receiver", "frame": None}]
            result = service.annotate("P100065", "epp",
                                      annotation_pass="roles")
            exports = ExportService(
                config=service.config, aero=service.aero,
                cdli=service.cdli, ledger=service.ledger,
                submitter=DirectorySubmitter(Path(tmp) / "out"))
            answer = exports.handle_webhook({
                "timestamp": "1", "projectId": 1,
                "documentId": int(result.payload["document_id"]),
                "documentName": "P100065.tsv",
                "documentState": "CURATION_FINISHED"})
            self.assertEqual(answer.payload["status"], "submitted",
                             answer.payload)
            conll = (Path(answer.payload["reference"]) /
                     "P100065.conll").read_text(encoding="utf-8")
            self.assertNotIn("Role=", conll)
            provenance = json.loads(
                (Path(answer.payload["reference"]) / "provenance.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(provenance["pass"], "roles")


if __name__ == "__main__":
    unittest.main()
