"""Golden round-trip tests: CDLI-CoNLL -> CoNLL-U -> CDLI-CoNLL must be
byte-identical modulo the normalisations declared in docs/CONVENTIONS.md
(which parse+serialize applies, so the reference is the canonical
serialisation of the original file)."""

import unittest
from pathlib import Path

from inception_bridge import from_conllu, parse, serialize, to_conllu
from inception_bridge.convert import escape_misc, unescape_misc

DATA = Path(__file__).parent / "data"


class CorpusRoundTripTests(unittest.TestCase):
    def test_corpus_round_trips_byte_identical(self):
        paths = sorted(DATA.glob("*.conll"))
        self.assertGreaterEqual(len(paths), 4)
        for path in paths:
            with self.subTest(text=path.name):
                doc = parse(path.read_text(encoding="utf-8"),
                            source=path.name)
                canonical = serialize(doc)
                back = serialize(from_conllu(to_conllu(doc),
                                             source=path.name))
                self.assertEqual(back, canonical)

    def test_conllu_output_is_well_formed(self):
        for path in sorted(DATA.glob("*.conll")):
            with self.subTest(text=path.name):
                doc = parse(path.read_text(encoding="utf-8"),
                            source=path.name)
                lines = to_conllu(doc).splitlines()
                self.assertTrue(lines[0].startswith("# sent_id = "))
                rows = [l for l in lines if l and not l.startswith("#")]
                self.assertEqual(len(rows), len(doc.tokens))
                for i, row in enumerate(rows, start=1):
                    fields = row.split("\t")
                    self.assertEqual(len(fields), 10)
                    self.assertEqual(fields[0], str(i))
                    self.assertIn("CdliId=", fields[9])
                    if fields[6] not in ("_", "0"):
                        self.assertLessEqual(int(fields[6]), len(rows))


class InceptionExportQuirkTests(unittest.TestCase):
    """from_conllu must key on CdliId, not trust INCEpTION's numbering."""

    def conllu_for(self, name="P100065.conll"):
        doc = parse((DATA / name).read_text(encoding="utf-8"), source=name)
        return serialize(doc), to_conllu(doc)

    def test_renumbered_tokens_and_extra_misc_survive(self):
        canonical, conllu = self.conllu_for()
        mangled = []
        for line in conllu.splitlines():
            fields = line.split("\t")
            if len(fields) == 10:
                fields[9] += "|SpaceAfter=No"  # INCEpTION-style extra
                line = "\t".join(fields)
            mangled.append(line)
        back = serialize(from_conllu("\n".join(mangled) + "\n"))
        self.assertEqual(back, canonical)

    def test_missing_cdli_id_fails_loudly(self):
        _, conllu = self.conllu_for()
        stripped = "\n".join(
            "\t".join(f.split("\t")[:9] + ["_"])
            if "\t" in f else f
            for f in conllu.splitlines()) + "\n"
        from inception_bridge import ConversionError
        with self.assertRaises(ConversionError) as ctx:
            from_conllu(stripped)
        self.assertIn("CdliId", str(ctx.exception))

    def test_two_sentences_rejected(self):
        _, conllu = self.conllu_for()
        from inception_bridge import ConversionError
        with self.assertRaises(ConversionError):
            from_conllu(conllu + "\n" + conllu)


class MiscEscapingTests(unittest.TestCase):
    def test_reserved_chars_round_trip(self):
        for value in ("a|b", "a=b", "50%", "a b\tc", "šag₄-ø"):
            with self.subTest(value=value):
                escaped = escape_misc(value)
                self.assertNotIn("|", escaped)
                self.assertNotIn("=", escaped)
                self.assertNotIn(" ", escaped)
                self.assertEqual(unescape_misc(escaped), value)


if __name__ == "__main__":
    unittest.main()
