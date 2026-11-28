import unittest
from pathlib import Path

from inception_bridge import ConversionError, cdli_conll
from inception_bridge.webanno_tsv import (CDLI_WORD_FEATURES_IN_PARTS,
                                          from_tsv, to_tsv)

DATA = Path(__file__).parent / "data"
SCHEMA_IN_PARTS = 2

TEXT = """#new_text=P102313
# ID\tFORM\tSEGM\tXPOSTAG\tHEAD\tDEPREL\tMISC
o.1.1\t1(gesz2)\t1(gesz)[sixty]\tNU\to.1.4\tnummod\tSentB=Y
o.1.4\tudu\tudu[sheep][-ø]\tN.ABS\t_\t_\t_
o.2.2\tmasz2\t_\t_\t_\t_\t_
o.4.2\tab-ba-sa6-ga-ta\tAbbasaga[R57][-ak]-ta\tPN.GEN.ABL\t_\t_\tRole=giver
r.1.1\tx-x-i3-li2\t_[1]\tPN\t_\t_\tLang=akk
r.2.1\ti3-dab5\ti[-n]-dab[seize//take_charge_of][-ø]\tFIN.3-SG-H-A.V.3-SG-P\t_\t_\tFrame=RECEIVE
r.3.2\tud-da\tzal[pass]-a\tNF.V.PT\t_\t_\tOther=x
"""


def cells_of(tsv: str, form: str) -> dict[str, str]:
    row = next(line for line in tsv.split("\n")
               if len(line.split("\t")) > 3 and line.split("\t")[2] == form)
    cells = row.split("\t")
    first = 3 + 2 + 1 + 1
    return dict(zip(CDLI_WORD_FEATURES_IN_PARTS,
                    cells[first:first + len(CDLI_WORD_FEATURES_IN_PARTS)]))


def with_cells(tsv: str, form: str, **changed) -> str:
    rows = tsv.split("\n")
    for index, row in enumerate(rows):
        cells = row.split("\t")
        if len(cells) > 3 and cells[2] == form:
            for feature, value in changed.items():
                place = 7 + CDLI_WORD_FEATURES_IN_PARTS.index(feature)
                cells[place] = value
            rows[index] = "\t".join(cells)
    return "\n".join(rows)


class WriterOfTheWordInPartsTests(unittest.TestCase):
    def setUp(self):
        self.document = cdli_conll.parse(TEXT)
        self.tsv = to_tsv(self.document, SCHEMA_IN_PARTS)

    def test_header_names_the_two_cdli_layers(self):
        self.assertIn("#T_SP=webanno.custom.CDLIComputed|cdliId", self.tsv)
        self.assertIn(
            "#T_SP=webanno.custom.CDLIWord|bearer|frame|labels|lang|"
            "lemma|misc|morph|person|pos|role|sentStart", self.tsv)

    def test_word_of_the_dictionary(self):
        cells = cells_of(self.tsv, "udu")
        self.assertEqual(cells["lemma"], "udu\\[sheep\\]")
        self.assertEqual(cells["morph"], "~\\[-ø\\]")
        self.assertEqual(cells["pos"], "N")
        self.assertEqual(cells["labels"], "~.ABS")
        self.assertEqual(cells["bearer"], "*")
        self.assertEqual(cells["sentStart"], "false")

    def test_sense_travels_with_the_lemma(self):
        self.assertEqual(cells_of(self.tsv, "i3-dab5")["lemma"],
                         "dab\\[seize//take\\_charge\\_of\\]")
        self.assertEqual(cells_of(self.tsv, "i3-dab5")["frame"], "RECEIVE")

    def test_name_with_its_bearer_and_role(self):
        cells = cells_of(self.tsv, "ab-ba-sa6-ga-ta")
        self.assertEqual(cells["lemma"], "Abbasaga")
        self.assertEqual(cells["bearer"], "R57")
        self.assertEqual(cells["role"], "giver")

    def test_sentence_start_language_and_other_misc(self):
        self.assertEqual(cells_of(self.tsv, "1(gesz2)")["sentStart"],
                         "true")
        self.assertEqual(cells_of(self.tsv, "x-x-i3-li2")["lang"], "akk")
        self.assertEqual(cells_of(self.tsv, "ud-da")["misc"], "Other=x")

    def test_word_without_annotation_has_empty_parts(self):
        cells = cells_of(self.tsv, "masz2")
        self.assertEqual(
            {cells[name] for name in ("lemma", "morph", "pos", "labels")},
            {"*"})

    def test_lemma_can_be_picked_though_the_labels_do_not_split(self):
        cells = cells_of(self.tsv, "ud-da")
        self.assertEqual(cells["lemma"], "zal\\[pass\\]")
        self.assertEqual(cells["morph"], "~-a")
        self.assertEqual(cells["pos"], "*")
        self.assertEqual(cells["labels"], "NF.V.PT")

    def test_name_written_as_an_underscore_is_a_value(self):
        self.assertEqual(cells_of(self.tsv, "x-x-i3-li2")["lemma"], "\\_")


class ReaderOfTheWordInPartsTests(unittest.TestCase):
    def setUp(self):
        self.document = cdli_conll.parse(TEXT)
        self.tsv = to_tsv(self.document, SCHEMA_IN_PARTS)

    def read(self, tsv, **options):
        return from_tsv(tsv, "P102313", **options)

    def rows(self, tsv, **options):
        return {token.cdli_id: token.row()
                for token in self.read(tsv, **options).tokens}

    def test_text_comes_back_the_same(self):
        self.assertEqual(cdli_conll.serialize(self.read(self.tsv)), TEXT)

    def test_every_golden_file_comes_back_the_same(self):
        files_checked = 0
        for path in sorted(DATA.rglob("*.conll")):
            try:
                document = cdli_conll.parse(
                    path.read_text(encoding="utf-8"))
            except ConversionError:
                continue
            read_back = from_tsv(to_tsv(document, SCHEMA_IN_PARTS),
                                 document.text_id)
            read_back.extra_comments = document.extra_comments
            for sent, back in zip(document.tokens, read_back.tokens):
                self.assertEqual(
                    (back.cdli_id, back.form, back.segm, back.xpos,
                     back.head, back.deprel,
                     sorted(back.misc.split("|"))),
                    (sent.cdli_id, sent.form, sent.segm, sent.xpos,
                     sent.head, sent.deprel,
                     sorted(sent.misc.split("|"))), path.name)
            files_checked += 1
        self.assertGreater(files_checked, 10)

    def test_lemma_picked_under_the_same_morphology(self):
        rows = self.rows(with_cells(self.tsv, "udu",
                                    lemma="udu\\[ram//breeding\\_ram\\]"))
        self.assertIn("udu[ram//breeding_ram][-ø]\tN.ABS", rows["o.1.4"])

    def test_lemma_and_part_of_speech_given_to_a_bare_word(self):
        rows = self.rows(with_cells(self.tsv, "masz2",
                                    lemma="masz\\[goat\\]", pos="N"))
        self.assertIn("masz[goat]\tN\t", rows["o.2.2"])

    def test_name_picked_without_a_bearer_gets_the_one_not_looked_at(self):
        read = self.read(with_cells(self.tsv, "masz2",
                                    lemma="Ludingira", pos="PN"))
        self.assertIn("Ludingira[1]\tPN\t", read.tokens[2].row())
        self.assertIn("no bearer", read.reader_notes[0])

    def test_features_become_misc_keys(self):
        rows = self.rows(with_cells(self.tsv, "udu", sentStart="true",
                                    role="theme", lang="akk"))
        self.assertTrue(rows["o.1.4"].endswith(
            "\tSentB=Y|Lang=akk|Role=theme"))

    def test_word_id_comes_from_the_words_as_sent(self):
        without_the_id = "\n".join(
            "\t".join(cells[:6] + ["*"] + cells[7:])
            if len(cells := row.split("\t")) > 3 and not row.startswith("#")
            else row for row in self.tsv.split("\n"))
        with self.assertRaises(ConversionError):
            self.read(without_the_id)
        words = [(token.cdli_id, token.form)
                 for token in self.document.tokens]
        self.assertEqual(
            cdli_conll.serialize(self.read(without_the_id,
                                           words_as_sent=words)), TEXT)

    def test_parts_that_make_no_analysis_are_reported(self):
        for changed, wording in (
                ({"lemma": "*"}, "no lemma is picked"),
                ({"morph": "\\[-ø\\]"}, "must hold ~ once"),
                ({"pos": "*"}, "no part of speech is picked"),
                ({"labels": "ABS"}, "must hold ~ once"),
                ({"bearer": "R5"}, "belongs to a name")):
            with self.assertRaises(ConversionError) as raised:
                self.read(with_cells(self.tsv, "udu", **changed))
            self.assertIn(wording, str(raised.exception), changed)
            self.assertIn("o.1.4", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
