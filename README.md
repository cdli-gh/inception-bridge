# inception-bridge

Bridge between CDLI and INCEpTION: texts in (CDLI-CoNLL -> CoNLL-U,
imported via the remote API) and annotations out (CoNLL-U export ->
CDLI-CoNLL -> submission queue).

Current state: all four development phases of `docs/PLAN.md` are
implemented: conversion layer (Phase 1), import-path service (Phase 2),
CDLI-side button (Phase 3, in the CakePHP app) and export path
(Phase 4: webhook, reconciliation, submission). Next is Phase 5, the
pilot. Texts without a stored annotation are tokenised from ATF into a
skeleton on import, so annotation can start from a bare
transliteration.

- `docs/CONVENTIONS.md` - the normative format contract (read first)
- `docs/PLAN.md` - phased development plan, with amendments
- `inception_bridge/` - stdlib-only Python package (>= 3.10):
  conversion (`cdli_conll`, `convert`, `projection`) and the service
  (`service`, `server`, `aero`, `cdli_api`, `ledger`, `config`)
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
project), exports via AERO, converts back, reconciles against the
current CDLI source (conflicts are parked with a report, never
auto-submitted) and delivers through a submitter: a queue directory by
default, or GitHub pull requests with `"submission": {"kind":
"github"}`.

## Conversion usage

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
