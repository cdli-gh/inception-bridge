import json
import logging
import tempfile
import unittest
from pathlib import Path

from inception_bridge import automated_line, cdli_conll, passes
from inception_bridge.export_service import ExportService
from inception_bridge.submitter import DirectorySubmitter
from inception_bridge.three_way_merge import merge

from test_service import make_service
from test_three_way_merge import TEXT_AT_IMPORT, changed, document, row_of

logging.disable(logging.CRITICAL)

SUMERIAN_WORDS = "linguistic annotation Sumerian"
SUMERIAN_MORPHOLOGY = "linguistic annotation Akkadian"


class AutomatedLineTests(unittest.TestCase):
    def test_line_naming_no_layer_stands_for_every_layer(self):
        self.assertEqual(
            automated_line.comments_after_a_checked_pass(
                ["#automated annotation", "# kept"],
                passes.WORDS.names_on_the_automated_line),
            ["#automated annotation: morph; quantities; syntax; roles",
             "# kept"])

    def test_checked_layers_leave_the_line(self):
        self.assertEqual(
            automated_line.comments_after_a_checked_pass(
                ["#automated annotation: POS; morph"],
                passes.MORPHOLOGY_PASS.names_on_the_automated_line),
            ["#automated annotation: POS"])

    def test_line_with_nothing_left_goes(self):
        self.assertEqual(
            automated_line.comments_after_a_checked_pass(
                ["# automated_annotation: Morph"],
                passes.MORPHOLOGY_PASS.names_on_the_automated_line),
            [])

    def test_text_without_the_line_keeps_its_comments(self):
        self.assertEqual(
            automated_line.comments_after_a_checked_pass(
                ["# a note"], passes.WORDS.names_on_the_automated_line),
            ["# a note"])

    def test_every_pass_takes_at_least_one_layer_off_the_line(self):
        for annotation_pass in passes.PASSES.values():
            self.assertTrue(annotation_pass.names_on_the_automated_line)
            self.assertTrue(set(
                annotation_pass.names_on_the_automated_line).issubset(
                passes.NAMES_OF_EVERY_LAYER_ON_THE_AUTOMATED_LINE))


class ArcsOfTheQuantitiesPassTests(unittest.TestCase):
    def test_only_arcs_of_quantities_are_read_back(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("1(gesz)[sixty]\tNU\t_\t_", "1(gesz)[sixty]\tNU\to.1.4"
             "\tnummod"),
            ("iti[month]\tN\t_\t_", "iti[month]\tN\tr.2.1\tobl"))
        outcome = merge(
            document(TEXT_AT_IMPORT), document(inception),
            document(TEXT_AT_IMPORT),
            fields_read_back=passes.QUANTITIES.fields_read_back,
            relations_read_back=passes.QUANTITIES.relations_read_back)
        self.assertIn("\to.1.4\tnummod\t",
                      row_of(outcome.document, "o.1.1"))
        self.assertIn("iti[month]\tN\t_\t_\t",
                      row_of(outcome.document, "r.3.1"))
        self.assertEqual(len(outcome.changes_left_out_of_the_pass), 1)

    def test_arc_of_a_quantity_can_be_removed(self):
        base = changed(
            TEXT_AT_IMPORT,
            ("1(gesz)[sixty]\tNU\t_\t_", "1(gesz)[sixty]\tNU\to.1.4"
             "\tnummod"))
        outcome = merge(
            document(base), document(TEXT_AT_IMPORT), document(base),
            fields_read_back=passes.QUANTITIES.fields_read_back,
            relations_read_back=passes.QUANTITIES.relations_read_back)
        self.assertIn("1(gesz)[sixty]\tNU\t_\t_\t",
                      row_of(outcome.document, "o.1.1"))


class PassesInTheFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name, document_format="ctsv3")
        self.service.config.routing_of_the_passes = {
            "words": {"sux": SUMERIAN_WORDS,
                      "sumerian": SUMERIAN_WORDS},
            "morphology": {"sux": SUMERIAN_MORPHOLOGY,
                           "sumerian": SUMERIAN_MORPHOLOGY}}
        self.exports = ExportService(
            config=self.service.config, aero=self.service.aero,
            cdli=self.service.cdli, ledger=self.service.ledger,
            submitter=DirectorySubmitter(
                Path(self.tmp.name) / "submissions"))

    def webhook(self, document_id, project_id, timestamp="1000"):
        return {"timestamp": timestamp, "projectId": project_id,
                "documentId": document_id,
                "documentName": "P100065.tsv",
                "documentState": "CURATION_FINISHED"}

    def test_unknown_pass(self):
        result = self.service.annotate("P100065", "epp",
                                       annotation_pass="spelling")
        self.assertEqual(result.payload["code"], "unknown_pass")

    def test_pass_without_a_project(self):
        result = self.service.annotate("P100065", "epp",
                                       annotation_pass="roles")
        self.assertEqual(result.http_status, 422)
        self.assertEqual(result.payload["code"], "pass_not_configured")

    def test_pass_goes_to_its_own_project(self):
        result = self.service.annotate("P100065", "epp",
                                       annotation_pass="words")
        self.assertEqual(result.payload["status"], "imported",
                         result.payload)
        self.assertEqual(result.payload["project"], SUMERIAN_WORDS)
        self.assertEqual(result.payload["pass"], "words")
        record = self.service.ledger.find("P100065", SUMERIAN_WORDS)
        self.assertEqual(record.annotation_pass, "words")

    def test_text_is_in_one_pass_at_a_time(self):
        first = self.service.annotate("P100065", "epp",
                                      annotation_pass="words")
        refused = self.service.annotate("P100065", "epp",
                                        annotation_pass="morphology")
        self.assertEqual(refused.http_status, 409)
        self.assertEqual(refused.payload["code"], "open_in_another_pass")
        self.assertEqual(refused.payload["annotation_pass"], "words")

        document_id = int(first.payload["document_id"])
        submitted = self.exports.handle_webhook(
            self.webhook(document_id, 1))
        self.assertEqual(submitted.payload["status"], "submitted",
                         submitted.payload)
        allowed = self.service.annotate("P100065", "epp",
                                        annotation_pass="morphology")
        self.assertEqual(allowed.payload["status"], "imported",
                         allowed.payload)
        status = self.service.text_status("P100065")
        self.assertEqual(
            {one["pass"]: one["still_open"]
             for one in status.payload["projects"]},
            {"words": False, "morphology": True})

    def test_words_pass_reads_back_its_own_fields_only(self):
        self.cdli.conll[100065] = self.cdli.conll[100065].replace(
            "\no.1.1\t", "\n#automated annotation\no.1.1\t", 1)
        result = self.service.annotate("P100065", "epp",
                                       annotation_pass="words")
        document_id = int(result.payload["document_id"])
        exported = self.inception.curated[document_id].decode("utf-8")
        self.assertIn("webanno.custom.CDLIWord|bearer|frame|labels",
                      exported)
        self.inception.curated[document_id] = exported.replace(
            "\tNU\t", "\tNUM\t").replace(
            "~.GEN.ABS", "~.GEN.ERG").encode("utf-8")
        answer = self.exports.handle_webhook(
            self.webhook(document_id, 1))
        self.assertEqual(answer.payload["status"], "submitted",
                         answer.payload)
        bundle = Path(answer.payload["reference"])
        submitted = cdli_conll.parse(
            (bundle / "P100065.conll").read_text(encoding="utf-8"))
        rows = {token.cdli_id: token.row() for token in submitted.tokens}
        self.assertIn("1(u)[ten]\tNUM\t", rows["o.1.1"])
        self.assertIn("lugal[king][-ak][-ø]\tN.GEN.ABS\t", rows["r.1.4"])
        self.assertEqual(
            submitted.extra_comments,
            ["#automated annotation: morph; quantities; syntax; roles"])
        provenance = json.loads(
            (bundle / "provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(provenance["pass"], "words")
        self.assertEqual(
            len(provenance["merge"]["changes_left_out_of_the_pass"]), 2)

    def test_document_sent_without_a_pass_reads_everything_back(self):
        result = self.service.annotate("P100065", "epp")
        document_id = int(result.payload["document_id"])
        exported = self.inception.curated[document_id].decode("utf-8")
        self.inception.curated[document_id] = exported.replace(
            "N.GEN.ABS", "N.GEN.ERG").encode("utf-8")
        answer = self.exports.handle_webhook(
            self.webhook(document_id, 1))
        conll = (Path(answer.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn("lugal[king][-ak][-ø]\tN.GEN.ERG\t", conll)


if __name__ == "__main__":
    unittest.main()
