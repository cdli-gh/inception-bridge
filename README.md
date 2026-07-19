# inception-bridge

Bridge between CDLI and INCEpTION: texts in (CDLI-CoNLL -> CoNLL-U,
imported via the remote API) and annotations out (CoNLL-U export ->
CDLI-CoNLL -> submission queue).

Current state: the conversion layer (Phase 1 of `docs/PLAN.md`) is
implemented in `inception_bridge/`; the bridge service itself (import
and export endpoints) comes next.

- `docs/CONVENTIONS.md` - the normative format contract (read first)
- `docs/PLAN.md` - phased development plan, with amendments
- `inception_bridge/` - stdlib-only Python package (>= 3.10)
- `tests/` - unit and golden round-trip tests; `tests/data/invalid/`
  holds real corrupt files that must be rejected with a report

## Usage

```sh
# convert for INCEpTION import
python3 -m inception_bridge to-conllu P100065.conll

# convert an INCEpTION export back
python3 -m inception_bridge from-conllu P100065.conllu

# verify a file survives the loop byte-identically
python3 -m inception_bridge roundtrip P100065.conll

# run the tests
python3 -m unittest discover -s tests
```

As a library:

```python
from inception_bridge import parse, serialize, to_conllu, from_conllu

doc = parse(cdli_conll_text, source="P100065")
conllu = to_conllu(doc)                  # to INCEpTION
doc2 = from_conllu(exported_conllu)      # back from INCEpTION
assert serialize(doc2) == serialize(doc)
```

Conversion failures raise `ConversionError` carrying a full per-line
`issues` report; nothing is ever imported silently degraded.

`inception_bridge/mapping.json` (UPOS/FEATS projection tables) is
inherited from `../CDLI-CoNLL-to-CoNLLU-Converter`; that tool is
otherwise superseded here (see amendment 1 in `docs/PLAN.md`).
