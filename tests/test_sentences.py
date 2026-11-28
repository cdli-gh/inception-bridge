import unittest
from pathlib import Path

from inception_bridge import (ConversionError, cdli_conll, from_conllu,
                              from_tsv, parse, serialize, to_conllu,
                              to_tsv)
from inception_bridge import formats
from inception_bridge.cdli_conll import (sentence_groups,
                                         sentence_issues)

DATA = Path(__file__).parent / "data"
MARKED = DATA / "golden" / "literary_sentences.conll"


def marked_doc():
    return parse(MARKED.read_text(encoding="utf-8"),
                 source=MARKED.name)


class SentenceMarkerTests(unittest.TestCase):
    def test_groups_split_on_markers_first_implicit(self):
        groups = sentence_groups(marked_doc())
        self.assertEqual([len(g) for g in groups], [2, 3, 2])
        self.assertEqual(groups[1][0].cdli_id, "o.2.1")

    def test_unmarked_document_is_one_group(self):
        doc = parse((DATA / "P100065.conll").read_text(
            encoding="utf-8"), source="P100065")
        self.assertEqual(len(sentence_groups(doc)), 1)
        self.assertEqual(sentence_issues(doc), [])

    def test_clean_marked_document_has_no_issues(self):
        self.assertEqual(sentence_issues(marked_doc()), [])

    def test_arc_crossing_a_boundary_is_reported(self):
        doc = marked_doc()
        crossing = next(t for t in doc.tokens
                        if t.cdli_id == "o.2.1")
        crossing.head = "o.1.2"
        issues = sentence_issues(doc)
        self.assertEqual(len(issues), 1)
        self.assertIn("another marked sentence", issues[0].message)


class DerivedConlluTests(unittest.TestCase):
    def test_split_export_shape(self):
        conllu = to_conllu(marked_doc(), split_sentences=True)
        lines = conllu.splitlines()
        self.assertEqual(lines[0], "# newdoc id = P900008")
        sent_ids = [l for l in lines if l.startswith("# sent_id")]
        self.assertEqual(sent_ids, [f"# sent_id = P900008-s{n}"
                                    for n in (1, 2, 3)])
        # heads are sentence-local: e2 hangs from in-du3, token 3 of
        # its own sentence, although in-du3 is the fifth token overall
        e2_row = next(l for l in lines if "CdliId=o.2.1" in l)
        self.assertEqual(e2_row.split("\t")[6], "3")

    def test_split_round_trips_via_cdli_ids(self):
        doc = marked_doc()
        back = from_conllu(to_conllu(doc, split_sentences=True),
                           source=MARKED.name)
        self.assertEqual(serialize(back), serialize(doc))

    def test_unmarked_split_equals_single_sentence_form(self):
        doc = parse((DATA / "P100065.conll").read_text(
            encoding="utf-8"), source="P100065")
        self.assertEqual(to_conllu(doc, split_sentences=True),
                         to_conllu(doc))

    def test_crossing_arc_fails_the_split_export(self):
        doc = marked_doc()
        next(t for t in doc.tokens
             if t.cdli_id == "o.2.1").head = "o.1.2"
        with self.assertRaises(ConversionError):
            to_conllu(doc, split_sentences=True)
        # the transport form does not split, so it still renders
        self.assertIn("CdliId=o.2.1", to_conllu(doc))

    def test_transport_payload_stays_single_sentence(self):
        payload = formats.render(marked_doc(), formats.CONLLU)
        self.assertNotIn("# newdoc", payload)
        self.assertEqual(payload.count("# sent_id"), 1)
        self.assertNotIn("\n\n", payload)

    def test_multi_sentence_without_newdoc_is_rejected(self):
        conllu = to_conllu(marked_doc(), split_sentences=True)
        stripped = "\n".join(l for l in conllu.splitlines()
                             if not l.startswith("# newdoc")) + "\n"
        with self.assertRaises(ConversionError) as ctx:
            from_conllu(stripped)
        self.assertIn("newdoc", str(ctx.exception))


class MarkerTransportTests(unittest.TestCase):
    def test_marker_survives_the_tsv_transport(self):
        doc = marked_doc()
        back = from_tsv(to_tsv(doc), doc.text_id)
        back.extra_comments = list(doc.extra_comments)
        self.assertEqual(serialize(back), serialize(doc))
        marked = [t.cdli_id for t in back.tokens
                  if cdli_conll.starts_sentence(t)]
        self.assertEqual(marked, ["o.2.1", "r.1.1"])


if __name__ == "__main__":
    unittest.main()
