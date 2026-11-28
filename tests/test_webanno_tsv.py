import unittest
from pathlib import Path

from inception_bridge import ConversionError, cdli_conll
from inception_bridge.webanno_tsv import (CDLI_WORD_TYPE, from_tsv,
                                          to_tsv)

DATA = Path(__file__).parent / "data"


def corpus_doc(name="P100065.conll"):
    return cdli_conll.parse((DATA / name).read_text(encoding="utf-8"),
                            source=name)


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.doc = corpus_doc()
        self.tsv = to_tsv(self.doc)
        self.lines = self.tsv.splitlines()

    def test_matches_committed_snapshot(self):
        snapshot = (DATA / "tsv" / "P100065.tsv").read_text(
            encoding="utf-8")
        self.assertEqual(self.tsv, snapshot)

    def test_header_and_body_separation(self):
        self.assertEqual(self.lines[0], "#FORMAT=WebAnno TSV 3.3")
        header_end = next(i for i, l in enumerate(self.lines)
                          if not l)
        self.assertEqual(self.lines[header_end:header_end + 2],
                         ["", ""])
        self.assertTrue(
            self.lines[header_end + 2].startswith("#Text="))
        for line in self.lines[1:header_end]:
            self.assertRegex(line, r"^#T_(SP|RL)=")

    def test_one_sentence_per_surface_line(self):
        texts = [l for l in self.lines if l.startswith("#Text=")]
        line_keys = []
        for token in self.doc.tokens:
            key = token.cdli_id.rsplit(".", 1)[0]
            if not line_keys or line_keys[-1] != key:
                line_keys.append(key)
        self.assertEqual(len(texts), len(line_keys))

    def test_token_rows_end_with_tab_and_count_matches(self):
        rows = [l for l in self.lines if l and not l.startswith("#")]
        self.assertEqual(len(rows), len(self.doc.tokens))
        for row in rows:
            self.assertTrue(row.endswith("\t"))
            self.assertEqual(len(row.rstrip("\t").split("\t")), 16)

    def test_offsets_are_continuous_across_sentences(self):
        sentences = []
        for line in self.lines:
            if line.startswith("#Text="):
                sentences.append((line[len("#Text="):], []))
            elif line and not line.startswith("#"):
                sentences[-1][1].append(line.rstrip("\t").split("\t"))
        start = 0
        for text, rows in sentences:
            expected = start
            for cells in rows:
                begin, end = map(int, cells[1].split("-"))
                self.assertEqual(begin, expected)
                self.assertGreater(end, begin)
                expected = end + 1
            self.assertEqual(expected - 1, start + len(text))
            start += len(text) + 1  # the newline joining sentences

    def test_cross_line_head_becomes_cross_sentence_arc(self):
        # o.1.3 hangs from o.3.1: sentence 1 token 3 governed by 3-1
        row = next(l for l in self.lines if l.startswith("1-3\t"))
        cells = row.rstrip("\t").split("\t")
        self.assertEqual(cells[-1], "3-1")
        self.assertEqual(cells[-2], "basic")

    def test_root_is_a_self_loop(self):
        doc = corpus_doc("golden/literary_crossline.conll")
        rows = [l for l in to_tsv(doc).splitlines()
                if l and not l.startswith("#")]
        root_row = next(r for r in rows if "\tmu-un-du3\t" in r)
        cells = root_row.rstrip("\t").split("\t")
        self.assertEqual(cells[-1], cells[0])
        self.assertEqual(cells[-3], "root")

    def test_reserved_characters_escaped_in_values_not_forms(self):
        # the token text column is raw document text (reference
        # serializer behaviour); feature values are escaped; #Text
        # escapes only backslash and control characters
        doc = corpus_doc("golden/reserved_chars.conll")
        lines = to_tsv(doc).splitlines()
        rows = [l.rstrip("\t").split("\t") for l in lines
                if l and not l.startswith("#")]
        self.assertEqual([r[2] for r in rows],
                         ["a*b", "c;d_e", "f->g", "h\\i"])
        self.assertIn("a\\*b\\[star//special\\]", rows[0])
        self.assertIn("k=v\\|w", rows[0])
        self.assertIn("x\\->y\\;z", rows[3])
        text = next(l for l in lines if l.startswith("#Text="))
        self.assertEqual(text, "#Text=a*b c;d_e f->g h\\\\i")

    def test_astral_forms_use_utf16_offsets(self):
        doc = cdli_conll.Document(text_id="P1", tokens=[
            cdli_conll.Token("o.1.1", "\U00012000"),
            cdli_conll.Token("o.1.2", "an")])
        rows = [l for l in to_tsv(doc).splitlines()
                if l and not l.startswith("#")]
        self.assertEqual(rows[0].split("\t")[1], "0-2")
        self.assertEqual(rows[1].split("\t")[1], "3-5")

    def test_deprel_without_head_fails_loudly(self):
        doc = cdli_conll.Document(text_id="P1", tokens=[
            cdli_conll.Token("o.1.1", "a", deprel="nsubj")])
        with self.assertRaises(ConversionError) as ctx:
            to_tsv(doc)
        self.assertIn("DEPREL", str(ctx.exception))


def mangle_rows(tsv, transform):
    lines = []
    for line in tsv.splitlines():
        if line and not line.startswith("#"):
            line = transform(line)
        if line is not None:
            lines.append(line)
    return "\n".join(lines) + "\n"


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.doc = corpus_doc()
        self.canonical = cdli_conll.serialize(self.doc)
        self.tsv = to_tsv(self.doc)

    def read(self, tsv):
        returned = from_tsv(tsv, "P100065", source="test")
        returned.extra_comments = list(self.doc.extra_comments)
        return cdli_conll.serialize(returned)

    def test_clean_round_trip(self):
        self.assertEqual(self.read(self.tsv), self.canonical)

    def test_sentence_id_lines_are_ignored(self):
        with_ids = self.tsv.replace("#Text=", "#Sentence.id=x\n#Text=")
        self.assertEqual(self.read(with_ids), self.canonical)

    def test_extra_layer_from_the_project_is_ignored(self):
        # INCEpTION exports every project layer; simulate an added
        # NamedEntity span layer with one unannotated column
        ner = "#T_SP=de.tudarmstadt.ukp.dkpro.core.api.ner.type" \
              ".NamedEntity|value"
        tsv = self.tsv.replace(
            "#T_RL=", ner + "\n#T_RL=", 1)
        tsv = mangle_rows(tsv, lambda row: "\t".join(
            row.rstrip("\t").split("\t")[:13] + ["_"]
            + row.rstrip("\t").split("\t")[13:]) + "\t")
        self.assertEqual(self.read(tsv), self.canonical)

    def test_stacked_cdli_word_fails(self):
        tsv = self.tsv.replace("\to.1.1\t", "\to.1.1[1]|o.9.9[2]\t")
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(tsv, "P100065")
        self.assertIn("stacked", str(ctx.exception))

    def test_multi_token_cdli_word_fails(self):
        tsv = self.tsv.replace("\to.1.1\t", "\tspan[7]\t")
        tsv = tsv.replace("\to.1.2\t", "\tspan[7]\t")
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(tsv, "P100065")
        self.assertIn("multi-token", str(ctx.exception))

    def test_missing_cdli_word_fails(self):
        def blank_word(row):
            cells = row.rstrip("\t").split("\t")
            if cells[0] == "1-1":
                cells[6:13] = ["_"] * 7
            return "\t".join(cells) + "\t"
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(mangle_rows(self.tsv, blank_word), "P100065")
        self.assertIn("CDLI Word", str(ctx.exception))

    def words_as_sent(self):
        return [(token.cdli_id, token.form) for token in self.doc.tokens]

    @staticmethod
    def without_the_word_annotation_of(tsv_id):
        def blank_word(row):
            cells = row.rstrip("\t").split("\t")
            if cells[0] == tsv_id:
                cells[6:13] = ["_"] * 7
            return "\t".join(cells) + "\t"
        return blank_word

    def test_deleted_cdli_word_keeps_its_identity_from_the_words_sent(self):
        returned = from_tsv(
            mangle_rows(self.tsv,
                        self.without_the_word_annotation_of("1-1")),
            "P100065", words_as_sent=self.words_as_sent())
        first = returned.tokens[0]
        self.assertEqual(
            (first.cdli_id, first.form, first.segm, first.xpos,
             first.misc),
            ("o.1.1", "1(u)", "_", "_", "_"))
        self.assertEqual(returned.words_without_annotation, ["o.1.1"])
        self.assertIn("deleted", returned.reader_notes[0])
        self.assertEqual(returned.tokens[1].head, "o.1.1")
        self.assertEqual(len(returned.tokens), len(self.doc.tokens))

    def test_deleted_cdli_word_of_another_form_still_fails(self):
        words_of_another_text = self.words_as_sent()
        words_of_another_text[0] = ("o.1.1", "2(u)")
        with self.assertRaises(ConversionError):
            from_tsv(
                mangle_rows(self.tsv,
                            self.without_the_word_annotation_of("1-1")),
                "P100065", words_as_sent=words_of_another_text)

    def test_edited_or_emptied_word_id_is_put_back(self):
        for replacement in ("o.9.9", "*"):
            def change_the_id(row):
                cells = row.rstrip("\t").split("\t")
                if cells[0] == "1-1":
                    self.assertEqual(cells[6], "o.1.1")
                    cells[6] = replacement
                return "\t".join(cells) + "\t"
            returned = from_tsv(mangle_rows(self.tsv, change_the_id),
                                "P100065",
                                words_as_sent=self.words_as_sent())
            self.assertEqual(returned.tokens[0].cdli_id, "o.1.1")
            self.assertEqual(returned.tokens[0].segm, "1(u)[ten]")
            self.assertEqual(returned.words_without_annotation, [])
            self.assertEqual(len(returned.reader_notes), 1)

    def test_clean_export_leaves_no_reader_notes(self):
        returned = from_tsv(self.tsv, "P100065",
                            words_as_sent=self.words_as_sent())
        self.assertEqual(returned.reader_notes, [])
        self.assertEqual(returned.words_without_annotation, [])

    def test_sub_token_annotation_fails(self):
        def add_subtoken(row):
            if row.startswith("1-1\t"):
                cells = row.rstrip("\t").split("\t")
                sub = [cells[0] + ".1", "0-2", "1("] + \
                    ["_"] * (len(cells) - 3)
                return row + "\n" + "\t".join(sub) + "\t"
            return row
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(mangle_rows(self.tsv, add_subtoken), "P100065")
        self.assertIn("sub-token", str(ctx.exception))

    def test_two_dependency_heads_fail(self):
        def stack_dependency(row):
            cells = row.rstrip("\t").split("\t")
            if cells[0] == "1-2":
                cells[-3] = "*[1]|*[2]"
                cells[-2] = "basic[1]|basic[2]"
                cells[-1] = "1-1[0_1]|3-1[0_2]"
            return "\t".join(cells) + "\t"
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(mangle_rows(self.tsv, stack_dependency),
                     "P100065")
        self.assertIn("dependency heads", str(ctx.exception))

    def test_unknown_governor_fails(self):
        tsv = self.tsv.replace("\tbasic\t3-1\t", "\tbasic\t9-9\t")
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(tsv, "P100065")
        self.assertIn("9-9", str(ctx.exception))

    def test_missing_cdli_word_layer_fails(self):
        tsv = self.tsv.replace(CDLI_WORD_TYPE, "webanno.custom.Other")
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(tsv, "P100065")
        self.assertIn(CDLI_WORD_TYPE, str(ctx.exception))

    def test_disambiguation_ids_on_single_tokens_are_stripped(self):
        tsv = self.tsv.replace("\to.1.1\t", "\to.1.1[3]\t")
        self.assertEqual(self.read(tsv), self.canonical)

    def test_disambiguation_backslash_parity(self):
        from inception_bridge.webanno_tsv import _strip_disambiguation
        # escaped backslash before a real suffix: strip it
        self.assertEqual(_strip_disambiguation("a\\\\[3]"),
                         ("a\\\\", "3"))
        # escaped bracket: not a suffix
        self.assertEqual(_strip_disambiguation("a\\[3]"),
                         ("a\\[3]", None))

    def test_missing_canonical_feature_fails(self):
        # a project whose CDLIWord layer lost the segm feature must
        # park, not silently wipe every SEGM on submission
        tsv = self.tsv.replace("|misc|segm|sense", "|misc|sense")
        tsv = mangle_rows(tsv, lambda row: "\t".join(
            cell for i, cell in
            enumerate(row.rstrip("\t").split("\t")) if i != 10) + "\t")
        with self.assertRaises(ConversionError) as ctx:
            from_tsv(tsv, "P100065")
        self.assertIn("segm", str(ctx.exception))

    def test_missing_dependency_layer_means_no_arcs(self):
        # INCEpTION omits layers without annotations from the header,
        # so an arc-free document has no #T_RL entry at all
        tsv = "\n".join(l for l in self.tsv.splitlines()
                        if not l.startswith("#T_RL=")) + "\n"
        tsv = mangle_rows(tsv, lambda row: "\t".join(
            row.rstrip("\t").split("\t")[:-3]) + "\t")
        returned = from_tsv(tsv, "P100065")
        self.assertTrue(all(t.head == "_" and t.deprel == "_"
                            for t in returned.tokens))
        self.assertEqual(len(returned.tokens), len(self.doc.tokens))


if __name__ == "__main__":
    unittest.main()
