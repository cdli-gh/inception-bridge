import unittest
from pathlib import Path

from inception_bridge import cdli_conll
from inception_bridge.segm import (SegmError, SegmUnit, derived_features,
                                   lexical_unit, split_units,
                                   validate_slots)

DATA = Path(__file__).parent / "data"

# Corpus tokens where SEGM slots and XPOSTAG labels do not align; the
# export gate skips unedited tokens because of cases like these. NF has
# no segment, as in the CDLI-CoNLL checker, so P100065 o.3.3
# zal[pass]-a NF.V.PT aligns.
KNOWN_MISALIGNED: set[tuple[str, str]] = set()


class SplitUnitsTests(unittest.TestCase):
    def assertUnits(self, segm, expected):
        self.assertEqual(
            [(u.base, u.gloss) for u in split_units(segm)], expected)

    def test_single_lexical_unit(self):
        self.assertUnits("iti[month]", [("iti", "month")])

    def test_trailing_morphemes_bind_to_nothing(self):
        self.assertUnits(
            "lugal[king][-ak][-ø]",
            [("lugal", "king"), ("", "-ak"), ("", "-ø")])

    def test_prefix_chain_and_bracketed_infix(self):
        self.assertUnits(
            "i-ni[-b]-la[weigh]-e-a",
            [("i", None), ("ni", None), ("", "-b"), ("la", "weigh"),
             ("e", None), ("a", None)])

    def test_unhyphenated_infix_after_separator(self):
        self.assertUnits(
            "nu-[b]-la[weigh][-e][-a]",
            [("nu", None), ("", "b"), ("la", "weigh"), ("", "-e"),
             ("", "-a")])

    def test_written_suffix(self):
        self.assertUnits("Minesz[1]-ta", [("Minesz", "1"), ("ta", None)])

    def test_unbalanced_brackets(self):
        for segm in ("b]", "la[weigh", "a[b[c]]", "]a["):
            with self.subTest(segm=segm):
                with self.assertRaises(SegmError):
                    split_units(segm)

    def test_empty_slots(self):
        for segm in ("", "_", "a--b", "-am"):
            with self.subTest(segm=segm):
                with self.assertRaises(SegmError):
                    split_units(segm)

    def test_text_after_bracket_group(self):
        with self.assertRaises(SegmError):
            split_units("a[b]c[d]e")


class DerivedFeatureTests(unittest.TestCase):
    def test_lexical_unit_skips_morphemes(self):
        units = split_units("nu-[b]-la[weigh][-e][-a]")
        self.assertEqual(lexical_unit(units), SegmUnit("la", "weigh"))

    def test_cf_gw_without_sense(self):
        self.assertEqual(derived_features("i-ni[-b]-la[weigh]-e-a"),
                         ("la", "weigh", ""))

    def test_guide_word_sense_split(self):
        self.assertEqual(derived_features("dug[speak//say]"),
                         ("dug", "speak", "say"))

    def test_name_guide_word_is_structural(self):
        self.assertEqual(derived_features("Lugalhegal[1]"),
                         ("Lugalhegal", "1", ""))

    def test_unparseable_and_empty_derive_nothing(self):
        self.assertEqual(derived_features("_"), ("", "", ""))
        self.assertEqual(derived_features("b]"), ("", "", ""))
        self.assertEqual(derived_features("i-ni-e"), ("", "", ""))


class SlotValidationTests(unittest.TestCase):
    def doc(self, segm, xpos):
        return cdli_conll.Document(text_id="P1", tokens=[
            cdli_conll.Token("o.1.1", "x", segm=segm, xpos=xpos)])

    def test_aligned_token_is_clean(self):
        self.assertEqual(
            validate_slots(self.doc("lugal[king][-ak][-ø]",
                                    "N.GEN.ABS")), [])

    def test_mismatch_is_reported(self):
        issues = validate_slots(self.doc("1(u)[ten]", "NU.GEN"))
        self.assertEqual(len(issues), 1)
        self.assertIn("slot", issues[0].message)

    def test_unparseable_segm_is_reported(self):
        issues = validate_slots(self.doc("b]", "V"))
        self.assertEqual(len(issues), 1)
        self.assertIn("does not parse", issues[0].message)

    def test_unannotated_columns_are_skipped(self):
        self.assertEqual(validate_slots(self.doc("_", "NU.GEN")), [])
        self.assertEqual(validate_slots(self.doc("b]", "_")), [])

    def test_nf_has_no_segment(self):
        self.assertEqual(validate_slots(self.doc("zal[pass]-a", "NF.V.PT")), [])
        self.assertEqual(len(validate_slots(self.doc("zal[pass]", "NF.V.PT"))), 1)

    def test_baseline_skips_unedited_tokens(self):
        doc = self.doc("zal[pass]-a", "V")
        baseline = {"o.1.1": ("zal[pass]-a", "V")}
        self.assertEqual(validate_slots(doc, baseline), [])
        self.assertEqual(len(validate_slots(doc, {})), 1)
        self.assertEqual(len(validate_slots(doc, None)), 1)

    def test_corpus_alignment_outside_known_exceptions(self):
        checked = 0
        for path in sorted(DATA.glob("*.conll")) + \
                sorted((DATA / "golden").glob("*.conll")):
            doc = cdli_conll.parse(path.read_text(encoding="utf-8"),
                                   source=path.name)
            for issue in validate_slots(doc):
                cdli_id = issue.message.split(":", 1)[0]
                self.assertIn((path.name, cdli_id), KNOWN_MISALIGNED,
                              issue.message)
                checked += 1
        self.assertEqual(checked, len(KNOWN_MISALIGNED))


if __name__ == "__main__":
    unittest.main()
