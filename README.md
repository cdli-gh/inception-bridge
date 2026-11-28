# inception-bridge

Bridge between CDLI and INCEpTION: texts in (CDLI-CoNLL -> WebAnno
TSV 3.3, imported via the remote API) and annotations out (TSV export
-> CDLI-CoNLL -> submission queue). CDLI-CoNLL stays canonical at
both boundaries; inside INCEpTION every canonical dimension (SEGM,
XPOS, MISC, dependencies) is an editable, curatable layer.

Current state: conversion layer (Phase 1), import-path service
(Phase 2), CDLI-side button (Phase 3, in the CakePHP app), export
path (Phase 4: webhook, reconciliation, submission) and the WebAnno
TSV transport (Phase 6, `"document_format": "ctsv3"`) are
implemented; the legacy CoNLL-U transport (`"conllu"`) stays
available until the TSV pilot (Phase 5) is stable. Texts without a
stored annotation are tokenised from ATF into a skeleton on import,
so annotation can start from a bare transliteration.

- `docs/CONVENTIONS.md` - the normative format contract (read first)
- `docs/LAYERS.md` - the INCEpTION project layer configuration the
  TSV transport binds to
- `docs/PLAN.md` - phased development plan, with amendments
- `inception_bridge/` - stdlib-only Python package (>= 3.10):
  conversion (`cdli_conll`, `webanno_tsv`, `segm`, `convert`,
  `projection`, `formats`) and the service (`service`, `server`,
  `aero`, `cdli_api`, `ledger`, `config`)
- `config.example.json`, `users.example.tsv` - bridge configuration;
  secrets come from the environment, never the file
- `tests/` - unit, golden round-trip, and real-HTTP end-to-end tests
  with fake AERO/CDLI backends; `tests/data/invalid/` holds real
  corrupt files that must be rejected with a report

The CDLI framework consumes this repository as a submodule at
`app/tools/inception-bridge` and runs it as a compose service; the
deployment configuration (routing table, project slugs, deep-link host)
lives there, not here. Tests need no dependencies: `python3 -m unittest
discover -s tests`.

## Running the bridge

```sh
cp config.example.json config.json   # edit: URLs, routing, users file
cp users.example.tsv users.tsv
export INCEPTION_BRIDGE_PASSWORD=... # AERO service account
export BRIDGE_API_KEY=...            # shared with the CDLI framework
python3 -m inception_bridge.server config.json
```

Endpoints: `POST /annotate` with `{"p_number": "P100065", "user":
"cdli-username"}` returns `{"status": "imported"|"existing",
"source": "annotation"|"atf-skeleton", "deep_link": ...}` or a
machine-readable error (`unknown_user`, `no_inscription`,
`unsupported_language`, `conversion_failed` with a per-line report,
...); `GET /texts/P100065` for ledger status; `POST /webhook` for
INCEpTION DOCUMENT_STATE notifications (auth also via `?token=`);
`GET /submissions?status=parked` for export monitoring; `GET /health`.
All but /health require the `X-Api-Key` header.

The export path triggers on CURATION_FINISHED (configurable per
project), exports via AERO, converts back, and merges field by field
with the text as it is on CDLI now, against the copy the ledger took
at import. A change made on one side only is kept; two different
changes of one field are a conflict, listed in the provenance for the
reviewer. A text whose words changed on CDLI and a merged file that
fails its checks are parked with a report, never auto-submitted
(docs/CONVENTIONS.md, "Merge with the CDLI text at export"). The result
goes out through a submitter: a queue directory by default, or GitHub
pull requests with `"submission": {"kind": "github"}`.

## Conversion usage

```sh
# validate CDLI-CoNLL outside INCEpTION: structure (columns, word
# IDs, HEAD references), SEGM/XPOSTAG slot alignment, and arcs
# crossing SentB=Y sentence boundaries
python3 -m inception_bridge check *.conll

# convert for INCEpTION import (TSV transport, or to-conllu)
python3 -m inception_bridge to-tsv P100065.conll

# convert an INCEpTION export back (text ID from the file name)
python3 -m inception_bridge from-tsv P100065.tsv

# verify a file survives the loop byte-identically
python3 -m inception_bridge roundtrip --format ctsv3 P100065.conll

# run the tests
python3 -m unittest discover -s tests
```

As a library:

```python
from inception_bridge import parse, serialize, to_tsv, from_tsv

doc = parse(cdli_conll_text, source="P100065")
tsv = to_tsv(doc)                        # to INCEpTION
doc2 = from_tsv(exported_tsv, "P100065")  # back from INCEpTION
doc2.extra_comments = doc.extra_comments  # comments do not ride TSV
assert serialize(doc2) == serialize(doc)
```

Conversion failures raise `ConversionError` carrying a full per-line
`issues` report; nothing is ever imported silently degraded.

`inception_bridge/mapping.json` (UPOS/FEATS projection tables) is
inherited from `../CDLI-CoNLL-to-CoNLLU-Converter`; that tool is
otherwise superseded here (see amendment 1 in `docs/PLAN.md`).
