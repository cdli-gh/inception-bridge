import unittest
from pathlib import Path

from inception_bridge import ConversionError, parse, serialize

DATA = Path(__file__).parent / "data"


class ParseNormalisationTests(unittest.TestCase):
    def test_short_rows_padded(self):
        doc = parse("#new_text=P1\no.1.1\tmasz-da\tmaszda[stone]\tN\n")
        tok = doc.tokens[0]
        self.assertEqual(tok.head, "_")
        self.assertEqual(tok.misc, "_")

    def test_empty_columns_beyond_the_seventh_are_dropped(self):
        doc = parse("#new_text=P1\no.1.1\tx\t_\tN\t_\t_\t_\t_\t_\n")
        self.assertEqual(doc.tokens[0].xpos, "N")
        self.assertEqual(doc.tokens[0].misc, "_")

    def test_trailing_tabs_stripped(self):
        doc = parse("#new_text=P1\t\t\t\no.1.1\tx\t_\t_\t\t\t\n")
        self.assertEqual(doc.text_id, "P1")
        self.assertEqual(doc.tokens[0].form, "x")

    def test_column_header_regenerated_not_duplicated(self):
        text = ("#new_text=P1\n"
                "# ID\tFORM\tSEGM\tXPOSTAG\tHEAD\tDEPREL\tMISC\n"
                "o.1.1\tx\t_\t_\t_\t_\t_\n")
        doc = parse(text)
        self.assertEqual(doc.extra_comments, [])
        self.assertEqual(serialize(doc), text)

    def test_serialize_parse_idempotent_on_corpus(self):
        for path in sorted(DATA.glob("*.conll")):
            with self.subTest(text=path.name):
                doc = parse(path.read_text(encoding="utf-8"),
                            source=path.name)
                once = serialize(doc)
                twice = serialize(parse(once, source=path.name))
                self.assertEqual(once, twice)


class ParseErrorTests(unittest.TestCase):
    def assert_issues(self, text, *fragments):
        with self.assertRaises(ConversionError) as ctx:
            parse(text)
        report = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, report)

    def test_missing_new_text_header(self):
        self.assert_issues("o.1.1\tx\t_\t_\t_\t_\t_\n", "#new_text=")

    def test_duplicate_ids(self):
        self.assert_issues(
            "#new_text=P1\no.1.1\tx\t_\t_\t_\t_\t_\n"
            "o.1.1\ty\t_\t_\t_\t_\t_\n",
            "duplicate word ID")

    def test_unknown_head(self):
        self.assert_issues(
            "#new_text=P1\no.1.1\tx\t_\t_\to.9.9\t_\t_\n",
            "HEAD 'o.9.9'")

    def test_too_many_columns(self):
        self.assert_issues(
            "#new_text=P1\no.1.1\tx\t_\t_\t_\t_\t_\textra\n",
            "8 columns")

    def test_all_issues_reported_at_once(self):
        with self.assertRaises(ConversionError) as ctx:
            parse("#new_text=P1\n"
                  "o.1.1\tx\t_\t_\to.9.9\t_\t_\n"
                  "o.1.1\ty\t_\t_\t_\t_\t_\textra\t_\n")
        self.assertEqual(len(ctx.exception.issues), 2)

    def test_known_bad_corpus_file_rejected(self):
        path = DATA / "invalid" / "P100149.conll"
        with self.assertRaises(ConversionError) as ctx:
            parse(path.read_text(encoding="utf-8"), source=path.name)
        self.assertIn("HEAD", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
