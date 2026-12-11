"""A new click after the work of a pass was delivered or held back."""

import json
import logging
import tempfile
import unittest

from inception_bridge.ledger import SubmissionRecord, utcnow

from test_service import make_service

logging.disable(logging.CRITICAL)


class FreshCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name)
        self.numeric = next(iter(self.cdli.conll))
        self.p_number = f"P{self.numeric:06d}"
        first = self.service.annotate(self.p_number, "epp")
        self.assertEqual(first.http_status, 201, first.payload)
        self.record = self.service.ledger.find(self.p_number)

    def end_the_work(self, status, detail=None):
        self.service.ledger.record_submission(SubmissionRecord(
            event_key=f"{status}-key", p_number=self.p_number,
            project=self.record.project,
            document_id=self.record.document_id, status=status,
            reference="", detail=json.dumps(detail or {}),
            created_at=utcnow()))

    def test_while_the_work_is_open_the_same_document_comes_back(self):
        again = self.service.annotate(self.p_number, "epp")
        self.assertEqual(again.payload["status"], "existing")
        self.assertEqual(self.inception.deleted_documents, [])

    def test_after_a_delivery_a_fresh_copy_replaces_the_document(self):
        self.end_the_work("submitted")
        again = self.service.annotate(self.p_number, "epp")
        self.assertEqual(again.http_status, 201, again.payload)
        self.assertEqual(again.payload["status"], "imported")
        self.assertEqual(self.inception.deleted_documents,
                         [int(self.record.document_id)])
        self.assertTrue(self.service.ledger.is_still_open(
            self.service.ledger.find(self.p_number)))

    def test_a_held_text_is_closed_and_says_why(self):
        self.end_the_work("parked", {
            "code": "source_conflict",
            "report": ["1 word read differently on CDLI"],
            "provenance": {"annotators": [{"cdli_user": "anna"}]}})
        self.assertFalse(self.service.ledger.is_still_open(self.record))
        status = self.service.text_status(self.p_number).payload
        held = status["projects"][0]["held"]
        self.assertEqual(held["code"], "source_conflict")
        self.assertEqual(held["report"], ["1 word read differently on CDLI"])
        self.assertEqual(held["finished_by"], ["anna"])
        again = self.service.annotate(self.p_number, "epp")
        self.assertEqual(again.payload["status"], "imported")
        status = self.service.text_status(self.p_number).payload
        self.assertIsNone(status["projects"][0]["held"])


if __name__ == "__main__":
    unittest.main()
