import logging
import tempfile
import unittest
from pathlib import Path

logging.disable(logging.CRITICAL)

from inception_bridge.aero import AeroClient
from inception_bridge.cdli_api import CdliClient
from inception_bridge.config import BridgeConfig
from inception_bridge.ledger import Ledger
from inception_bridge.service import BridgeService

from fakes import FakeCdli, FakeInception


def make_service(tmpdir, users=None, routing=None,
                 document_format="conllu"):
    fake_inception = FakeInception()
    fake_cdli = FakeCdli()
    config = BridgeConfig(
        inception_url="http://inception.test",
        inception_username="bridge", inception_password="secret",
        deep_link_template="{url}/p/{project_id}/annotate/{document_id}",
        cdli_url="http://cdli.test",
        routing=routing if routing is not None else {
            "sumerian": "linguistic annotation Sumerian",
            "sux": "linguistic annotation Sumerian",
            "akkadian": "linguistic annotation Akkadian"},
        language_priority=["sumerian", "akkadian"],
        users=users if users is not None else {"epp": "epp-inception"},
        ledger_file=str(Path(tmpdir) / "ledger.sqlite"),
        document_format=document_format)
    service = BridgeService(
        config=config,
        aero=AeroClient(config.inception_url, "bridge", "secret",
                        config.deep_link_template,
                        transport=fake_inception),
        cdli=CdliClient(config.cdli_url, transport=fake_cdli),
        ledger=Ledger(config.ledger_file))
    return service, fake_inception, fake_cdli


class AnnotateFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service, self.inception, self.cdli = make_service(
            self.tmp.name)

    def test_full_import_flow(self):
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.http_status, 201, result.payload)
        payload = result.payload
        self.assertEqual(payload["status"], "imported")
        self.assertEqual(payload["p_number"], "P100065")
        self.assertEqual(payload["project"],
                         "linguistic annotation Sumerian")
        self.assertEqual(
            payload["deep_link"],
            f"http://inception.test/p/1/annotate/{payload['document_id']}")
        # membership granted
        self.assertEqual(self.inception.permissions[1][0]["user"],
                         "epp-inception")
        # document landed in the right project with CoNLL-U content
        self.assertEqual(len(self.inception.documents[1]), 1)
        self.assertIn(b"CdliId=o.1.1", self.inception.imported_payloads[0])
        # ledger recorded
        record = self.service.ledger.find("P100065")
        self.assertIsNotNone(record)
        self.assertEqual(record.cdli_user, "epp")
        self.assertEqual(len(record.source_checksum), 64)

    def test_tsv_transport_imports_tsv_document(self):
        service, inception, _ = make_service(self.tmp.name,
                                             document_format="ctsv3")
        result = service.annotate("P100065", "epp")
        self.assertEqual(result.http_status, 201, result.payload)
        self.assertEqual(inception.documents[1][0]["name"],
                         "P100065.tsv")
        payload = inception.imported_payloads[0]
        self.assertIn(b'name="format"\r\n\r\nctsv3\r\n', payload)
        self.assertIn(b"#FORMAT=WebAnno TSV 3.3", payload)
        self.assertIn(b"webanno.custom.CDLIWord", payload)

    def test_cdli_host_header_is_sent_when_configured(self):
        from inception_bridge.cdli_api import ArtifactNotFound
        captured = {}

        def transport(method, url, headers, body):
            captured.update(headers)
            return 404, b""

        client = CdliClient("http://cdli.test", transport=transport,
                            host_header="localhost")
        with self.assertRaises(ArtifactNotFound):
            client.metadata(1)
        self.assertEqual(captured.get("Host"), "localhost")

    def test_second_call_skips_import_returns_same_link(self):
        first = self.service.annotate("P100065", "epp")
        second = self.service.annotate("P100065", "epp")
        self.assertEqual(second.http_status, 200)
        self.assertEqual(second.payload["status"], "existing")
        self.assertEqual(second.payload["deep_link"],
                         first.payload["deep_link"])
        self.assertEqual(len(self.inception.documents[1]), 1)

    def test_existing_document_without_ledger_is_adopted(self):
        self.service.annotate("P100065", "epp")
        Path(self.service.ledger.path).unlink()
        self.service.ledger.__init__(self.service.ledger.path)
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.http_status, 200)
        self.assertEqual(result.payload["status"], "existing")
        self.assertEqual(len(self.inception.documents[1]), 1)
        self.assertIsNotNone(self.service.ledger.find("P100065"))
        self.assertTrue(
            self.service.ledger.find("P100065").base_recorded_late)

    def test_role_listed_one_entry_per_role_is_not_granted_again(self):
        # the shape INCEpTION 42.2 gives
        self.inception.permissions[1] = [
            {"project": 1, "role": "ANNOTATOR", "user": "epp-inception"}]
        self.service.annotate("P100065", "epp")
        self.assertFalse(any(
            call.startswith("POST") and "/permissions/" in call
            for call in self.inception.calls))

    def test_project_routed_by_the_name_people_see(self):
        # INCEpTION 42.2: the slug under "name", the name under "title"
        self.inception.projects[0] = {
            "id": 1, "name": "la-sux", "slug": "la-sux",
            "title": "linguistic annotation Sumerian"}
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.payload["status"], "imported",
                         result.payload)

    def test_identity_sent_by_the_site_is_remembered(self):
        self.service.annotate("P100065", "someone",
                              inception_user="someone-in-inception")
        self.assertEqual(
            self.service.ledger.cdli_user_of("someone-in-inception"),
            "someone")
        self.assertIsNone(self.service.ledger.cdli_user_of("nobody"))

    def test_import_keeps_the_text_as_fetched_and_as_sent(self):
        self.service.annotate("P100065", "epp")
        record = self.service.ledger.find(
            "P100065", "linguistic annotation Sumerian")
        self.assertEqual(record.base_document, self.cdli.conll[100065])
        self.assertTrue(
            record.preannotated_document.startswith("#new_text=P100065"))
        self.assertFalse(record.base_recorded_late)

    def test_text_in_one_project_can_be_imported_into_another(self):
        self.service.annotate("P100065", "epp")
        self.service.config.routing["sux"] = \
            "linguistic annotation Akkadian"
        self.service.config.routing["sumerian"] = \
            "linguistic annotation Akkadian"
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.payload["status"], "imported")
        self.assertEqual(result.payload["project"],
                         "linguistic annotation Akkadian")
        self.assertEqual(len(self.inception.documents[1]), 1)
        self.assertEqual(len(self.inception.documents[2]), 1)
        status = self.service.text_status("P100065")
        self.assertEqual(
            sorted(one["project"]
                   for one in status.payload["projects"]),
            ["linguistic annotation Akkadian",
             "linguistic annotation Sumerian"])

    def test_unknown_user(self):
        result = self.service.annotate("P100065", "stranger")
        self.assertEqual(result.http_status, 404)
        self.assertEqual(result.payload["code"], "unknown_user")

    def test_account_not_yet_made_in_inception_is_an_unknown_user(self):
        self.inception.unknown_users.add("epp-inception")
        result = self.service.annotate("P100065", "epp")
        self.assertEqual(result.http_status, 404, result.payload)
        self.assertEqual(result.payload["code"], "unknown_user")
        self.assertEqual(self.inception.documents[1], [])
        self.inception.unknown_users.discard("epp-inception")
        again = self.service.annotate("P100065", "epp")
        self.assertEqual(again.http_status, 201, again.payload)
        self.assertEqual(again.payload["status"], "imported")

    def test_explicit_inception_user_wins_over_mapping(self):
        # framework passes the users-table value; no tsv entry needed
        result = self.service.annotate("P100065", "stranger",
                                       inception_user="db-linked")
        self.assertEqual(result.http_status, 201, result.payload)
        self.assertEqual(self.inception.permissions[1][0]["user"],
                         "db-linked")
        record = self.service.ledger.find("P100065")
        self.assertEqual(record.cdli_user, "stranger")
        self.assertEqual(record.inception_user, "db-linked")

    def test_unknown_artifact(self):
        result = self.service.annotate("P999999", "epp")
        self.assertEqual(result.http_status, 404)
        self.assertEqual(result.payload["code"], "artifact_not_found")

    def test_bad_p_number(self):
        result = self.service.annotate("Q000001", "epp")
        self.assertEqual(result.http_status, 400)
        self.assertEqual(result.payload["code"], "bad_p_number")

    def test_atf_fallback_builds_skeleton(self):
        result = self.service.annotate("P209904", "epp")
        self.assertEqual(result.http_status, 201, result.payload)
        self.assertEqual(result.payload["source"], "atf-skeleton")
        record = self.service.ledger.find("P209904")
        self.assertEqual(record.source_kind, "atf-skeleton")
        payload = self.inception.imported_payloads[-1]
        self.assertIn(b"CdliId=o.6.4", payload)
        self.assertIn(b"in-pa3", payload)

    def test_no_inscription_at_all(self):
        numeric = next(iter(self.cdli.conll))
        del self.cdli.conll[numeric]
        self.cdli.atf.pop(numeric, None)
        result = self.service.annotate(f"P{numeric}", "epp")
        self.assertEqual(result.http_status, 409)
        self.assertEqual(result.payload["code"], "no_inscription")

    def test_unsupported_language(self):
        numeric = next(iter(self.cdli.languages))
        self.cdli.languages[numeric] = [{"language": "Hittite"}]
        result = self.service.annotate(f"P{numeric}", "epp")
        self.assertEqual(result.http_status, 422)
        self.assertEqual(result.payload["code"], "unsupported_language")

    def test_the_atf_language_counts_only_without_a_catalogue_language(self):
        self.cdli.atf[209904] = self.cdli.atf[209904].replace(
            "#atf: lang", "#atf: lang sux\n#was:", 1) \
            if "#atf: lang" in self.cdli.atf[209904] \
            else "#atf: lang sux\n" + self.cdli.atf[209904]
        self.cdli.languages[209904] = [{"language": "Hittite",
                                        "inline_code": "hit"}]
        result = self.service.annotate("P209904", "epp")
        self.assertEqual(result.http_status, 422, result.payload)
        self.assertEqual(result.payload["code"], "unsupported_language")
        self.cdli.languages[209904] = []
        result = self.service.annotate("P209904", "epp")
        self.assertEqual(result.http_status, 201, result.payload)

    def test_conversion_failure_reports_lines(self):
        numeric = next(iter(self.cdli.languages))
        self.cdli.conll[numeric] = (
            "#new_text=P%d\no.1.1\tx\t_\t_\to.9.9\t_\t_\n" % numeric)
        result = self.service.annotate(f"P{numeric}", "epp")
        self.assertEqual(result.http_status, 422)
        self.assertEqual(result.payload["code"], "conversion_failed")
        self.assertTrue(any("o.9.9" in line
                            for line in result.payload["report"]))
        self.assertEqual(len(self.inception.imported_payloads), 0)

    def test_bilingual_routes_by_priority_akkadian_first_listed(self):
        numeric = next(iter(self.cdli.languages))
        self.cdli.languages[numeric] = [
            {"language": "Akkadian"}, {"language": "Sumerian"}]
        result = self.service.annotate(f"P{numeric}", "epp")
        self.assertEqual(result.payload["project"],
                         "linguistic annotation Sumerian")
        self.assertEqual(result.payload["language"], "sumerian")


class TextStatusTests(unittest.TestCase):
    def test_status_reflects_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, _, _ = make_service(tmp)
            missing = service.text_status("P100065")
            self.assertEqual(missing.http_status, 404)
            service.annotate("P100065", "epp")
            found = service.text_status("100065")
            self.assertEqual(found.http_status, 200)
            self.assertEqual(found.payload["p_number"], "P100065")
            self.assertEqual(found.payload["project"],
                             "linguistic annotation Sumerian")


if __name__ == "__main__":
    unittest.main()
