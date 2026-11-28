import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from inception_bridge.cdli_api import normalize_p
from inception_bridge.config import load_config, load_users
from inception_bridge.ledger import ImportRecord, Ledger, utcnow


class LedgerTests(unittest.TestCase):
    def test_record_find_upsert(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(str(Path(tmp) / "ledger.sqlite"))
            self.assertIsNone(ledger.find("P100065"))
            rec = ImportRecord("P100065", "proj", "42", "abc",
                               "epp", "epp-i", utcnow())
            ledger.record(rec)
            self.assertEqual(ledger.find("P100065").document_id, "42")
            ledger.record(ImportRecord("P100065", "proj", "43", "def",
                                       "epp", "epp-i", utcnow()))
            self.assertEqual(ledger.find("P100065").document_id, "43")
            self.assertEqual(len(ledger.all()), 1)

    def test_one_record_for_each_project_of_a_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(str(Path(tmp) / "ledger.sqlite"))
            ledger.record(ImportRecord(
                "P100065", "words", "42", "abc", "epp", "epp-i",
                "2026-11-27T10:00:00+00:00"))
            ledger.record(ImportRecord(
                "P100065", "roles", "77", "def", "epp", "epp-i",
                "2026-11-27T11:00:00+00:00"))
            self.assertEqual(
                ledger.find("P100065", "words").document_id, "42")
            self.assertEqual(
                ledger.find("P100065", "roles").document_id, "77")
            self.assertIsNone(ledger.find("P100065", "syntax"))
            self.assertEqual(ledger.find("P100065").project, "roles")
            self.assertEqual(
                [one.project for one in ledger.imports_of("P100065")],
                ["roles", "words"])
            self.assertEqual(ledger.imports_of("P999999"), [])

    def test_copies_of_the_text_are_kept_with_the_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(str(Path(tmp) / "ledger.sqlite"))
            ledger.record(ImportRecord(
                "P100065", "words", "42", "abc", "epp", "epp-i",
                utcnow(), base_document="as fetched",
                preannotated_document="as sent",
                base_recorded_late=True))
            record = ledger.find("P100065", "words")
            self.assertEqual(record.base_document, "as fetched")
            self.assertEqual(record.preannotated_document, "as sent")
            self.assertTrue(record.base_recorded_late)

    def test_ledger_of_an_older_bridge_gains_the_new_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = str(Path(tmp) / "ledger.sqlite")
            older = sqlite3.connect(ledger_file)
            older.executescript("""
                CREATE TABLE imports (
                    id INTEGER PRIMARY KEY,
                    p_number TEXT NOT NULL,
                    project TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    source_checksum TEXT NOT NULL,
                    cdli_user TEXT NOT NULL,
                    inception_user TEXT NOT NULL,
                    imported_at TEXT NOT NULL,
                    source_kind TEXT NOT NULL DEFAULT 'annotation',
                    UNIQUE (p_number, project)
                );
                INSERT INTO imports (p_number, project, document_id,
                    source_checksum, cdli_user, inception_user,
                    imported_at)
                VALUES ('P100065', 'proj', '42', 'abc', 'epp', 'epp-i',
                        '2026-08-24T04:48:00+00:00');
            """)
            older.commit()
            older.close()

            ledger = Ledger(ledger_file)
            record = ledger.find("P100065", "proj")
            self.assertEqual(record.document_id, "42")
            self.assertIsNone(record.base_document)
            self.assertFalse(record.base_recorded_late)
            ledger.record(ImportRecord(
                "P100066", "proj", "43", "def", "epp", "epp-i",
                utcnow(), base_document="as fetched"))
            self.assertEqual(
                ledger.find("P100066").base_document, "as fetched")


class NormalizePTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(normalize_p("P100065"), ("P100065", 100065))
        self.assertEqual(normalize_p("100065"), ("P100065", 100065))
        self.assertEqual(normalize_p("p1113472"), ("P1113472", 1113472))
        self.assertEqual(normalize_p("P000123"), ("P000123", 123))
        for bad in ("Q000001", "P", "", "P12345678", "P0"):
            with self.assertRaises(ValueError):
                normalize_p(bad)


class ConfigTests(unittest.TestCase):
    def test_load_config_and_users(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "users.tsv").write_text(
                "# comment\nepp\tepp-inception\n", encoding="utf-8")
            (base / "config.json").write_text(json.dumps({
                "inception": {"url": "http://i.test/",
                              "username": "bridge",
                              "password_env": "TEST_INCEPTION_PW"},
                "cdli": {"url": "http://c.test/"},
                "routing": {"Sumerian": "proj-sux"},
                "language_priority": ["Sumerian"],
                "api_key_env": "TEST_BRIDGE_KEY",
            }), encoding="utf-8")
            os.environ["TEST_INCEPTION_PW"] = "pw"
            os.environ["TEST_BRIDGE_KEY"] = "key"
            try:
                config = load_config(base / "config.json")
            finally:
                del os.environ["TEST_INCEPTION_PW"]
                del os.environ["TEST_BRIDGE_KEY"]
            self.assertEqual(config.inception_url, "http://i.test")
            self.assertEqual(config.inception_password, "pw")
            self.assertEqual(config.api_key, "key")
            self.assertEqual(config.routing, {"sumerian": "proj-sux"})
            self.assertEqual(config.users, {"epp": "epp-inception"})
            self.assertTrue(config.ledger_file.endswith("ledger.sqlite"))

    def test_missing_password_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "users.tsv").write_text("", encoding="utf-8")
            (base / "config.json").write_text(json.dumps({
                "inception": {"url": "http://i.test",
                              "username": "bridge",
                              "password_env": "TEST_UNSET_PW"},
                "cdli": {"url": "http://c.test"},
                "routing": {},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(base / "config.json")

    def test_bad_users_line_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "users.tsv"
            path.write_text("epp epp-no-tab\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_users(path)

    def test_missing_users_file_is_empty_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_users(Path(tmp) / "nope.tsv"), {})


if __name__ == "__main__":
    unittest.main()
