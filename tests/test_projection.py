import unittest

from inception_bridge.projection import feats_of, lemma_of, pos_tag_of, upos_of


class UposTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(upos_of("N"), "NOUN")
        self.assertEqual(upos_of("NU"), "NUM")
        self.assertEqual(upos_of("PN"), "PROPN")

    def test_first_tag_in_string_order_wins(self):
        self.assertEqual(upos_of("NU.GEN.COP-3-SG"), "NUM")
        self.assertEqual(upos_of("FIN.L1.3-SG-NH-P.V.3-SG-A.SUB"), "VERB")

    def test_unannotated_and_unmapped(self):
        self.assertEqual(upos_of("_"), "_")
        self.assertEqual(upos_of("NF.PT"), "X")

    def test_pos_tag_of_the_templatic_string(self):
        self.assertEqual(pos_tag_of("FIN.L1.3-SG-NH-P.V.3-SG-A.SUB"), "V")
        self.assertEqual(pos_tag_of("NF.V.PT"), "V")
        self.assertEqual(pos_tag_of("PN.GEN.TERM"), "PN")
        self.assertEqual(pos_tag_of("_"), "_")


class FeatsTests(unittest.TestCase):
    def test_noun_default_number(self):
        self.assertEqual(feats_of("N"), "Number=Sing")

    def test_propn_animacy(self):
        self.assertEqual(feats_of("PN"), "Animacy=Hum|Number=Sing")

    def test_case_from_templatic_string(self):
        self.assertEqual(feats_of("MN.ABL"), "Case=Abl|Number=Sing")

    def test_verbform_normalised_no_space(self):
        feats = feats_of("FIN.3-SG-H-A.V.3-SG-P")
        self.assertIn("VerbForm=Fin", feats)
        self.assertNotIn(" ", feats)

    def test_unannotated(self):
        self.assertEqual(feats_of("_"), "_")


class LemmaTests(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(lemma_of("kugbabbar[silver]"),
                         "kugbabbar[silver]")
        self.assertEqual(lemma_of("1(u)[ten]"), "1(u)[ten]")

    def test_name_with_case_suffix(self):
        self.assertEqual(lemma_of("Minesz[1]-ta"), "Minesz[1]")

    def test_verb_with_prefix_chain(self):
        self.assertEqual(lemma_of("i-ni[-b]-la[weigh]-e-a"), "la[weigh]")
        self.assertEqual(lemma_of("b-i-n-dug[speak][-ø]"),
                         "dug[speak]")

    def test_infix_bracket_without_hyphen(self):
        self.assertEqual(lemma_of("nu-[b]-la[weigh][-e][-a]"),
                         "la[weigh]")

    def test_broken_sign(self):
        self.assertEqual(lemma_of("_[_]"), "_")
        self.assertEqual(lemma_of("_"), "_")


if __name__ == "__main__":
    unittest.main()
