import unittest
from pathlib import Path

from inception_bridge import cdli_conll
from inception_bridge.word_parts import (WordParts, assemble_word,
                                         split_word)

GOLDEN = Path(__file__).parent / "data" / "golden"


class SplitWordTests(unittest.TestCase):
    def test_noun_with_unwritten_morphemes(self):
        parts = split_word("lugal[king][-ak][-ø]", "N.GEN.ABS")
        self.assertEqual(parts, WordParts(
            citation_form="lugal", guide_word="king",
            morphology="~[-ak][-ø]", part_of_speech="N",
            labels="~.GEN.ABS"))
        self.assertEqual(parts.lemma, "lugal[king]")

    def test_verb_with_prefix_and_sense(self):
        parts = split_word("i3-dab[seize//take_charge_of][-ø]",
                           "VEN.V.3-SG-P")
        self.assertEqual(parts.citation_form, "dab")
        self.assertEqual(parts.guide_word, "seize")
        self.assertEqual(parts.sense, "take_charge_of")
        self.assertEqual(parts.morphology, "i3-~[-ø]")
        self.assertEqual(parts.part_of_speech, "V")
        self.assertEqual(parts.labels, "VEN.~.3-SG-P")

    def test_name_carries_its_bearer(self):
        parts = split_word("Abbasaga[1]-ta", "PN.ABL")
        self.assertEqual(parts.lemma, "Abbasaga")
        self.assertEqual(parts.bearer, "1")
        self.assertEqual(parts.guide_word, "")
        self.assertEqual(split_word("Ururirua[R57]", "PN").bearer, "R57")

    def test_bare_lemma_has_no_morphology_and_no_labels(self):
        parts = split_word("udu[sheep]", "N")
        self.assertEqual(parts.morphology, "")
        self.assertEqual(parts.labels, "")

    def test_word_without_annotation_is_empty(self):
        self.assertTrue(split_word("_", "_").is_empty)

    def test_slots_and_labels_of_different_counts_stay_whole(self):
        self.assertIsNone(split_word("zal[pass]-a", "NF.V.PT"))

    def test_segm_that_does_not_parse_stays_whole(self):
        self.assertIsNone(split_word("b]", "VERB"))
        self.assertIsNone(split_word("_", "N"))


class AssembleWordTests(unittest.TestCase):
    def test_lemma_changed_under_the_same_morphology(self):
        parts = split_word("lugal[king][-ak][-ø]", "N.GEN.ABS")
        changed = WordParts(**{**vars(parts), "guide_word": "owner"})
        self.assertEqual(assemble_word(changed),
                         ("lugal[owner][-ak][-ø]", "N.GEN.ABS"))

    def test_sense_added(self):
        parts = split_word("kiszib[seal]", "N")
        with_sense = WordParts(**{**vars(parts),
                                  "sense": "sealed_tablet"})
        self.assertEqual(assemble_word(with_sense),
                         ("kiszib[seal//sealed_tablet]", "N"))

    def test_empty_parts_give_empty_columns(self):
        self.assertEqual(assemble_word(WordParts()), ("_", "_"))

    def test_parts_that_do_not_fit_together(self):
        self.assertIsNone(assemble_word(WordParts(morphology="~[-ø]")))
        self.assertIsNone(assemble_word(WordParts(citation_form="udu")))
        self.assertIsNone(assemble_word(WordParts(
            citation_form="udu", guide_word="sheep", bearer="1")))
        self.assertIsNone(assemble_word(WordParts(
            citation_form="udu", guide_word="sheep", labels="~.ABS")))

    def test_every_golden_word_that_splits_comes_back_the_same(self):
        words_checked = 0
        for path in sorted(GOLDEN.glob("*.conll")):
            document = cdli_conll.parse(
                path.read_text(encoding="utf-8"), source=path.name)
            for token in document.tokens:
                parts = split_word(token.segm, token.xpos)
                if parts is None:
                    continue
                words_checked += 1
                self.assertEqual(assemble_word(parts),
                                 (token.segm, token.xpos),
                                 f"{path.name} {token.cdli_id}")
        self.assertGreater(words_checked, 50)


if __name__ == "__main__":
    unittest.main()
