import unittest

from inception_bridge import cdli_conll
from inception_bridge.three_way_merge import (BEARER, LEMMA,
                                              PART_OF_SPEECH, SENSE,
                                              merge, misc_column,
                                              misc_items,
                                              problems_of_the_tree)

TEXT_AT_IMPORT = """#new_text=P102313
# ID\tFORM\tSEGM\tXPOSTAG\tHEAD\tDEPREL\tMISC
o.1.1\t1(gesz2)\t1(gesz)[sixty]\tNU\t_\t_\t_
o.1.4\tudu\tudu[sheep][-ø]\tN.ABS\t_\t_\t_
o.2.2\tmasz2\t_\t_\t_\t_\t_
o.4.2\tab-ba-sa6-ga-ta\tAbbasaga[1]-ta\tPN.ABL\t_\t_\t_
r.2.1\ti3-dab5\ti3-dab[seize][-ø]\tVEN.V.3-SG-P\t_\t_\t_
r.3.1\titi\titi[month]\tN\t_\t_\t_
r.3.2\tses-da-gu7\tzal[pass]-a\tNF.V.PT\t_\t_\t_
"""


def document(text: str) -> cdli_conll.Document:
    return cdli_conll.parse(text, source="test")


def changed(text: str, *replacements: tuple[str, str]) -> str:
    for old, new in replacements:
        if old not in text:
            raise AssertionError(f"{old!r} is not in the text")
        text = text.replace(old, new, 1)
    return text


def row_of(merged: cdli_conll.Document, cdli_id: str) -> str:
    return next(token.row() for token in merged.tokens
                if token.cdli_id == cdli_id)


class RuleOfTheMergeTests(unittest.TestCase):
    def merged(self, inception_text, site_text, **options):
        return merge(document(TEXT_AT_IMPORT), document(inception_text),
                     document(site_text), **options)

    def test_nothing_changed(self):
        outcome = self.merged(TEXT_AT_IMPORT, TEXT_AT_IMPORT)
        self.assertEqual(cdli_conll.serialize(outcome.document),
                         TEXT_AT_IMPORT)
        self.assertEqual(outcome.conflicts, [])
        self.assertEqual(outcome.fields_taken_from_inception, 0)
        self.assertEqual(outcome.fields_taken_from_the_site, 0)

    def test_changed_in_inception_only(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT, ("udu[sheep][-ø]", "udu[ram][-ø]")),
            TEXT_AT_IMPORT)
        self.assertIn("udu[ram][-ø]", row_of(outcome.document, "o.1.4"))
        self.assertEqual(outcome.fields_taken_from_inception, 1)

    def test_changed_on_the_site_only(self):
        outcome = self.merged(
            TEXT_AT_IMPORT,
            changed(TEXT_AT_IMPORT, ("udu[sheep][-ø]", "udu[ram][-ø]")))
        self.assertIn("udu[ram][-ø]", row_of(outcome.document, "o.1.4"))
        self.assertEqual(outcome.fields_taken_from_the_site, 1)
        self.assertEqual(outcome.conflicts, [])

    def test_same_change_on_both_sides(self):
        both = changed(TEXT_AT_IMPORT, ("iti[month]", "itud[month]"))
        outcome = self.merged(both, both)
        self.assertIn("itud[month]", row_of(outcome.document, "r.3.1"))
        self.assertEqual(outcome.conflicts, [])

    def test_two_different_changes_are_a_conflict(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT, ("udu[sheep][-ø]", "udu[ram][-ø]")),
            changed(TEXT_AT_IMPORT, ("udu[sheep][-ø]", "udu[ewe][-ø]")))
        self.assertIn("udu[ram][-ø]", row_of(outcome.document, "o.1.4"))
        self.assertEqual(len(outcome.conflicts), 1)
        conflict = outcome.conflicts[0]
        self.assertEqual(
            (conflict.cdli_id, conflict.field_name, conflict.base_value,
             conflict.inception_value, conflict.site_value),
            ("o.1.4", LEMMA, "udu sheep", "udu ram", "udu ewe"))

    def test_sense_from_the_site_and_morphology_from_inception(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT,
                    ("i3-dab[seize][-ø]\tVEN.V.3-SG-P",
                     "i3-dab[seize][-ø]\tVEN.V.3-SG-S")),
            changed(TEXT_AT_IMPORT,
                    ("i3-dab[seize][-ø]",
                     "i3-dab[seize//take_charge_of][-ø]")))
        self.assertEqual(
            row_of(outcome.document, "r.2.1"),
            "r.2.1\ti3-dab5\ti3-dab[seize//take_charge_of][-ø]"
            "\tVEN.V.3-SG-S\t_\t_\t_")
        self.assertEqual(outcome.conflicts, [])

    def test_bearer_from_the_site_and_case_from_inception(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT, ("PN.ABL", "PN.GEN")),
            changed(TEXT_AT_IMPORT, ("Abbasaga[1]-ta",
                                     "Abbasaga[R57]-ta")))
        self.assertIn("Abbasaga[R57]-ta\tPN.GEN",
                      row_of(outcome.document, "o.4.2"))
        self.assertEqual(outcome.conflicts, [])

    def test_value_filled_before_inception_and_left_there_is_taken(self):
        with_the_filled_value = changed(
            TEXT_AT_IMPORT, ("masz2\t_\t_", "masz2\tmasz[goat]\tN"))
        outcome = self.merged(with_the_filled_value, TEXT_AT_IMPORT)
        self.assertIn("masz[goat]\tN", row_of(outcome.document, "o.2.2"))
        self.assertEqual(outcome.conflicts, [])

    def test_word_that_does_not_split_is_merged_whole(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT, ("NF.V.PT", "NF.V.F")),
            changed(TEXT_AT_IMPORT, ("zal[pass]-a", "zal[flow]-a")))
        self.assertIn("zal[flow]-a\tNF.V.F",
                      row_of(outcome.document, "r.3.2"))

    def test_value_removed_in_inception_is_listed(self):
        outcome = self.merged(
            changed(TEXT_AT_IMPORT, ("iti[month]\tN", "_\t_")),
            TEXT_AT_IMPORT)
        self.assertEqual(row_of(outcome.document, "r.3.1"),
                         "r.3.1\titi\t_\t_\t_\t_\t_")
        self.assertEqual(
            sorted(removed.field_name
                   for removed in outcome.values_removed_in_inception),
            [LEMMA, PART_OF_SPEECH])


class WordsOfTheSiteTests(unittest.TestCase):
    def test_word_added_on_the_site(self):
        site = changed(TEXT_AT_IMPORT, (
            "o.2.2\tmasz2", "o.2.1\t8(disz)\t8(disz)[one]\tNU\t_\t_\t_\n"
            "o.2.2\tmasz2"))
        outcome = merge(
            document(TEXT_AT_IMPORT),
            document(changed(TEXT_AT_IMPORT, ("iti[month]",
                                              "itud[month]"))),
            document(site))
        self.assertEqual(outcome.words_added_on_the_site, ["o.2.1"])
        self.assertIn("8(disz)[one]", row_of(outcome.document, "o.2.1"))
        self.assertIn("itud[month]", row_of(outcome.document, "r.3.1"))
        self.assertEqual(
            [token.cdli_id for token in outcome.document.tokens][:3],
            ["o.1.1", "o.1.4", "o.2.1"])

    def test_word_removed_on_the_site_loses_the_inception_work(self):
        site = changed(TEXT_AT_IMPORT, (
            "o.2.2\tmasz2\t_\t_\t_\t_\t_\n", ""))
        inception = changed(TEXT_AT_IMPORT,
                            ("masz2\t_\t_", "masz2\tmasz[goat]\tN"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(site))
        self.assertEqual(outcome.words_removed_on_the_site, ["o.2.2"])
        self.assertEqual(len(outcome.lost_work), 1)
        self.assertIn("masz[goat]", outcome.lost_work[0].inception_row)
        self.assertNotIn(
            "o.2.2", [token.cdli_id for token in outcome.document.tokens])

    def test_word_read_differently_on_the_site(self):
        site = changed(TEXT_AT_IMPORT, ("o.2.2\tmasz2", "o.2.2\tud5"))
        inception = changed(TEXT_AT_IMPORT,
                            ("masz2\t_\t_", "masz2\tmasz[goat]\tN"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(site))
        self.assertEqual(outcome.words_read_differently_on_the_site,
                         ["o.2.2"])
        self.assertEqual(row_of(outcome.document, "o.2.2"),
                         "o.2.2\tud5\t_\t_\t_\t_\t_")
        self.assertEqual(outcome.lost_work[0].cdli_id, "o.2.2")
        self.assertEqual(outcome.words_changed_on_the_site, 1)

    def test_export_without_the_words_that_were_sent(self):
        inception = changed(TEXT_AT_IMPORT, ("r.3.1\titi", "r.9.9\titi"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT))
        self.assertIsNone(outcome.document)
        self.assertTrue(outcome.words_not_as_sent)
        self.assertIn("r.9.9", outcome.words_not_as_sent[0])

    def test_comments_follow_the_site(self):
        site = changed(TEXT_AT_IMPORT, (
            "o.1.1\t1(gesz2)", "#automated annotation: POS\n"
            "o.1.1\t1(gesz2)"))
        outcome = merge(document(TEXT_AT_IMPORT),
                        document(TEXT_AT_IMPORT), document(site))
        self.assertEqual(outcome.document.extra_comments,
                         ["#automated annotation: POS"])


class MiscAndHeadsTests(unittest.TestCase):
    def test_misc_column_read_and_written(self):
        items = misc_items("SentB=Y|Lang=akk|Flag")
        self.assertEqual(items,
                         {"SentB": "Y", "Lang": "akk", "Flag": None})
        self.assertEqual(misc_column(items), "SentB=Y|Lang=akk|Flag")
        self.assertEqual(misc_column({}), "_")
        self.assertEqual(misc_items("_"), {})

    def test_misc_keys_are_merged_one_by_one(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("iti[month]\tN\t_\t_\t_", "iti[month]\tN\t_\t_\tSentB=Y"))
        site = changed(
            TEXT_AT_IMPORT,
            ("iti[month]\tN\t_\t_\t_", "iti[month]\tN\t_\t_\tLang=akk"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(site))
        self.assertTrue(row_of(outcome.document, "r.3.1")
                        .endswith("\tLang=akk|SentB=Y"))
        self.assertEqual(outcome.conflicts, [])

    def test_misc_key_removed_in_inception(self):
        base = changed(
            TEXT_AT_IMPORT,
            ("iti[month]\tN\t_\t_\t_", "iti[month]\tN\t_\t_\tSentB=Y"))
        outcome = merge(document(base), document(TEXT_AT_IMPORT),
                        document(base))
        self.assertTrue(row_of(outcome.document, "r.3.1").endswith("\t_"))
        self.assertEqual(
            outcome.values_removed_in_inception[0].field_name,
            "misc:SentB")

    def test_arc_drawn_in_inception_is_kept(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("1(gesz)[sixty]\tNU\t_\t_", "1(gesz)[sixty]\tNU\to.1.4"
             "\tnummod"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT))
        self.assertIn("\to.1.4\tnummod\t",
                      row_of(outcome.document, "o.1.1"))
        self.assertEqual(problems_of_the_tree(outcome.document), [])

    def test_arcs_from_both_sides_can_make_a_cycle(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("1(gesz)[sixty]\tNU\t_\t_", "1(gesz)[sixty]\tNU\to.1.4"
             "\tnummod"))
        site = changed(
            TEXT_AT_IMPORT,
            ("udu[sheep][-ø]\tN.ABS\t_\t_", "udu[sheep][-ø]\tN.ABS"
             "\to.1.1\tappos"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(site))
        problems = problems_of_the_tree(outcome.document)
        self.assertEqual(len(problems), 1)
        self.assertIn("cycle", problems[0])

    def test_word_without_head_is_no_cycle(self):
        debris = document(changed(
            TEXT_AT_IMPORT, ("r.3.1\titi", "_\titi")))
        self.assertEqual(problems_of_the_tree(debris), [])

    def test_arc_to_a_word_removed_on_the_site(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("1(gesz)[sixty]\tNU\t_\t_", "1(gesz)[sixty]\tNU\to.2.2"
             "\tnummod"))
        site = changed(TEXT_AT_IMPORT, (
            "o.2.2\tmasz2\t_\t_\t_\t_\t_\n", ""))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(site))
        problems = problems_of_the_tree(outcome.document)
        self.assertTrue(any("o.2.2" in problem for problem in problems))


class FieldsOfThePassTests(unittest.TestCase):
    words_pass = frozenset({LEMMA, SENSE, BEARER, PART_OF_SPEECH})

    def test_only_the_fields_of_the_pass_are_read_back(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("udu[sheep][-ø]\tN.ABS", "udu[ram][-ak]\tN.GEN"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT),
                        fields_read_back=self.words_pass)
        self.assertIn("udu[ram][-ø]\tN.ABS",
                      row_of(outcome.document, "o.1.4"))
        self.assertEqual(len(outcome.changes_left_out_of_the_pass), 2)

    def test_deleted_annotation_of_a_bare_word_empties_the_pass(self):
        inception = document(changed(
            TEXT_AT_IMPORT, ("iti[month]\tN", "_\t_")))
        inception.words_without_annotation.append("r.3.1")
        outcome = merge(document(TEXT_AT_IMPORT), inception,
                        document(TEXT_AT_IMPORT),
                        fields_read_back=self.words_pass)
        self.assertEqual(row_of(outcome.document, "r.3.1"),
                         "r.3.1\titi\t_\t_\t_\t_\t_")
        self.assertEqual(outcome.changes_left_out_of_the_pass, [])
        self.assertEqual(len(outcome.values_removed_in_inception), 2)

    def test_deleted_annotation_keeps_what_the_pass_cannot_remove(self):
        inception = document(changed(
            TEXT_AT_IMPORT, ("udu[sheep][-ø]\tN.ABS", "_\t_")))
        inception.words_without_annotation.append("o.1.4")
        outcome = merge(document(TEXT_AT_IMPORT), inception,
                        document(TEXT_AT_IMPORT),
                        fields_read_back=self.words_pass)
        self.assertIn("udu[sheep][-ø]\tN.ABS",
                      row_of(outcome.document, "o.1.4"))
        self.assertEqual(len(outcome.changes_left_out_of_the_pass), 1)
        self.assertIn("deleted",
                      outcome.changes_left_out_of_the_pass[0])
        self.assertEqual(outcome.values_removed_in_inception, [])

    def test_lemma_of_a_word_whose_labels_do_not_split(self):
        # zal[pass]-a has two slots and three labels: SEGM is merged by
        # parts, XPOSTAG whole, so a words pass can still give a lemma
        inception = changed(TEXT_AT_IMPORT, ("zal[pass]-a", "zal[flow]-a"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT),
                        fields_read_back=self.words_pass)
        self.assertIn("zal[flow]-a\tNF.V.PT",
                      row_of(outcome.document, "r.3.2"))
        self.assertEqual(outcome.changes_left_out_of_the_pass, [])

    def test_misc_key_outside_the_pass_is_not_taken(self):
        inception = changed(
            TEXT_AT_IMPORT,
            ("iti[month]\tN\t_\t_\t_",
             "iti[month]\tN\t_\t_\tRole=giver"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT),
                        fields_read_back=self.words_pass)
        self.assertTrue(row_of(outcome.document, "r.3.1").endswith("\t_"))
        outcome = merge(document(TEXT_AT_IMPORT), document(inception),
                        document(TEXT_AT_IMPORT),
                        fields_read_back=frozenset({"misc:Role"}))
        self.assertTrue(row_of(outcome.document, "r.3.1")
                        .endswith("\tRole=giver"))


if __name__ == "__main__":
    unittest.main()
