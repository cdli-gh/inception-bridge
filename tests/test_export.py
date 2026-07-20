import json
import logging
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


class ExportFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name)
        self.outbox = Path(self.tmp.name) / "submissions"
        self.exports = ExportService(
            config=self.service.config, aero=self.service.aero,
            cdli=self.service.cdli, ledger=self.service.ledger,
            submitter=DirectorySubmitter(self.outbox))
        result = self.service.annotate("P100065", "epp")
        self.document_id = int(result.payload["document_id"])
        self.inception.annotators[self.document_id] = [
            {"user": "epp-inception", "state": "COMPLETE"}]

    def curated_text(self):
        return self.inception.curated[self.document_id].decode("utf-8")

    def set_curated(self, text):
        self.inception.curated[self.document_id] = text.encode("utf-8")

    def test_clean_submission(self):
        result = self.exports.handle_webhook(
            webhook_payload(self.document_id))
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

    def test_annotation_changes_flow_through(self):
        # simulate a curator setting XPOS on the first token
        curated = self.curated_text().replace(
            "\tNU\t", "\tNU.EDITED\t", 1)
        self.set_curated(curated)
        result = self.exports.handle_webhook(
            webhook_payload(self.document_id))
        conll = (Path(result.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn("NU.EDITED", conll)

    def test_duplicate_delivery_is_idempotent(self):
        first = self.exports.handle_webhook(
            webhook_payload(self.document_id))
        second = self.exports.handle_webhook(
            webhook_payload(self.document_id))
        self.assertEqual(second.payload["status"], "duplicate")
        self.assertEqual(second.payload["event_key"],
                         first.payload["event_key"])
        self.assertEqual(len(self.service.ledger.list_submissions()), 1)

    def test_new_curation_timestamp_is_a_new_submission(self):
        self.exports.handle_webhook(
            webhook_payload(self.document_id, timestamp="1000"))
        result = self.exports.handle_webhook(
            webhook_payload(self.document_id, timestamp="2000"))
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
            webhook_payload(self.document_id))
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
            webhook_payload(self.document_id))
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
            webhook_payload(self.document_id))
        self.assertEqual(result.payload["status"], "parked")
        self.assertEqual(result.payload["code"],
                         "export_conversion_failed")

    def test_annotation_finished_uses_annotator_export(self):
        self.exports.config.webhook_triggers[
            "linguistic annotation Sumerian"] = ["ANNOTATION_FINISHED"]
        marked = self.curated_text().replace(
            "\tNU\t", "\tNU.BYANNOTATOR\t", 1)
        self.inception.annotations[self.document_id] = marked.encode(
            "utf-8")
        payload = webhook_payload(self.document_id,
                                  state="ANNOTATION_FINISHED")
        payload["user"] = "epp-inception"
        result = self.exports.handle_webhook(payload)
        self.assertEqual(result.payload["status"], "submitted")
        conll = (Path(result.payload["reference"]) /
                 "P100065.conll").read_text(encoding="utf-8")
        self.assertIn("NU.BYANNOTATOR", conll)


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
