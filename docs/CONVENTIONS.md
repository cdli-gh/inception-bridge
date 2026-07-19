# CDLI <-> INCEpTION conversion conventions

One page, normative. CDLI-CoNLL is canonical at both boundaries of the
round trip; CoNLL-U is the working format inside INCEpTION only.

## CoNLL-U emitted on import (bridge -> INCEpTION)

- One CoNLL-U sentence per text. Dependency heads routinely cross
  surface lines (e.g. P100065 o.1.3 -> o.3.1), and CoNLL-U forbids
  comment lines inside a sentence, so per-line sentences cannot hold the
  trees and line boundaries cannot be comments. Surface structure is
  carried by the word IDs instead (see CdliId below); revisit only if
  the pilot shows single-sentence texts are unusable in the editor.
- Sentence comments: `# sent_id = <text id>` (from `#new_text=`) and a
  derived `# text = ...` line, followed by any other comment lines from
  the source file, verbatim.
- MISC carries the canonical per-word fields, percent-escaped
  (`%`, `|`, `=`, space, tab, newline as `%25 %7C %3D %20 %09 %0A`):
  - `CdliId=` the hierarchical word ID (`o.1.1` = surface, line, word).
    Always present; everything keys on it.
  - `Segm=` the full SEGM string, omitted when SEGM is `_`.
  - `CdliMisc=` the CDLI MISC column, omitted when `_`.
- XPOS: the full templatic morphology string, verbatim. Canonical.
- LEMMA, UPOS, FEATS: derived projections for annotator convenience
  (tables from `mapping.json`; lemma = citation form guessed from SEGM).
  They are recomputed on import and discarded on export. FEATS names are
  normalised to UD spelling (`VerbForm`, no spaces), sorted order.
- HEAD/DEPREL: HEAD is the 1-based index of the head token, `0` for
  root, `_` when unannotated; DEPREL verbatim.

## CDLI-CoNLL accepted on export (INCEpTION -> bridge)

- Exactly one sentence per document; multi-word token ranges and empty
  nodes are rejected.
- Every token must carry `CdliId=` in MISC; token numbering and order
  come from the export but identity comes from CdliId, so INCEpTION may
  renumber and may add its own MISC attributes (they are dropped, except
  `Segm=`/`CdliMisc=` which are restored to their columns).
- XPOS is taken verbatim as the new templatic annotation; edited SEGM
  must be written to MISC `Segm=` (XPOS editing is the expected
  workflow; a format plugin is a follow-on decision).
- LEMMA, UPOS, FEATS from the export are discarded.

## Normalisations (the "byte-identical modulo" list)

Applied by `parse`/`serialize`; the round-trip guarantee is against the
canonical serialisation, which is idempotent:

1. trailing whitespace stripped from every line; blank lines dropped;
2. trailing empty fields dropped, then rows padded to 7 columns with
   `_`; empty interior fields become `_`;
3. exactly one `#new_text=<id>` header and the standard column header
   are (re)generated; other comment lines are preserved verbatim;
4. file ends with exactly one newline.

## ATF skeletons (texts without a stored annotation)

When an artifact has ATF but no CDLI-CoNLL, the bridge tokenises the
ATF into a skeleton: word IDs by the atf2conll-convertor rules
(surfaces o/r/t/b/l/ri, `@surface X`/`@face X` as X, `@seal N` as sN,
`@envelope` prefixes e, `@column N` adds colN, line labels keep
primes), FORM cleaned of `# [ ] < > ! ?`, `($ ... $)` spans dropped,
every other column `_`. The skeleton is recorded in the ledger as
`source_kind = atf-skeleton` and round-trips like any other document.

## Fail-loudly rules

Input is rejected with a full per-line report (never silently degraded)
when: a row has content beyond column 7; a word ID repeats or contains
whitespace; HEAD is neither `_`, `0`, nor a word ID present in the text;
the `#new_text=` header is missing or repeated; an exported token lacks
`CdliId`. Known corpus examples live in `tests/data/invalid/`.
