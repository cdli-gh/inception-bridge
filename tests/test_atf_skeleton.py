import unittest
from pathlib import Path

from inception_bridge import ConversionError, serialize, to_conllu
from inception_bridge.atf_skeleton import skeleton_from_atf

DATA = Path(__file__).parent / "data"
ATF = (DATA / "atf" / "P209904.atf").read_text(encoding="utf-8")


class SkeletonTests(unittest.TestCase):
    def test_ids_follow_atf2conll_rules(self):
        doc = skeleton_from_atf(ATF, "P209904")
        ids_forms = [(t.cdli_id, t.form) for t in doc.tokens]
        self.assertEqual(ids_forms[:3], [
            ("o.1.1", "1(u)"),          # ? stripped
            ("o.2.1", "1(u)"),          # [ ] ? stripped
            ("o.2.2", "x"),
        ])
        self.assertIn(("o.6.5", "in-pa3"), ids_forms)
        # seal 1, column 1 and 2
        self.assertIn(("s1.col1.1.1", "ur-{d}{asz}aszgi{gi4}"),
                      ids_forms)
        self.assertIn(("s1.col2.3.1", "dumu-ni"), ids_forms)
        # reverse had only $ and # lines: no r tokens
        self.assertFalse(any(i.startswith("r.") for i, _ in ids_forms))
        # everything else is unannotated
        self.assertTrue(all(t.segm == "_" and t.xpos == "_"
                            for t in doc.tokens))

    def test_skeleton_is_valid_cdli_conll_and_converts(self):
        doc = skeleton_from_atf(ATF, "P209904")
        text = serialize(doc)
        self.assertTrue(text.startswith("#new_text=P209904\n"))
        conllu = to_conllu(doc)
        self.assertIn("CdliId=o.6.4", conllu)

    def test_envelope_prefix(self):
        atf = ("&P000001 = test\n@envelope\n@reverse\n"
               "2. u4 kur2-e\n")
        doc = skeleton_from_atf(atf, "P000001")
        self.assertEqual([t.cdli_id for t in doc.tokens],
                         ["er.2.1", "er.2.2"])

    def test_dropped_spans_and_primes(self):
        atf = ("&P000001 = test\n@obverse\n"
               "1'. a ($ blank $) b\n")
        doc = skeleton_from_atf(atf, "P000001")
        self.assertEqual([(t.cdli_id, t.form) for t in doc.tokens],
                         [("o.1'.1", "a"), ("o.1'.2", "b")])

    def test_wrong_p_number_rejected(self):
        with self.assertRaises(ConversionError) as ctx:
            skeleton_from_atf(ATF, "P999999")
        self.assertIn("expected P999999", str(ctx.exception))

    def test_second_text_rejected(self):
        with self.assertRaises(ConversionError):
            skeleton_from_atf(ATF + "&P454560 = more\n@obverse\n1. a\n",
                              "P209904")

    def test_empty_atf_rejected(self):
        with self.assertRaises(ConversionError) as ctx:
            skeleton_from_atf("&P000001 = test\n@obverse\n$ broken\n",
                              "P000001")
        self.assertIn("no transliteration lines", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
