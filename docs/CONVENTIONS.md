# CDLI <-> INCEpTION conversion conventions

Normative. CDLI-CoNLL is canonical at both boundaries of the round
trip and is the storage format; whatever INCEpTION holds is a working
copy. The transport into and out of INCEpTION is WebAnno TSV 3.3
(`"document_format": "ctsv3"`); the CoNLL-U transport (`"conllu"`)
remains available until the TSV pilot is stable and is documented at
the end of this page.

## Decisions (2026-08, after the Augsburg meeting)

- Storage stays CDLI-CoNLL. CoNLL-U is a derived export only, never
  the source of truth.
- Transport into INCEpTION is WebAnno TSV, so every canonical
  dimension is an editable, curatable layer. MISC in the CoNLL-U
  transport preserved SEGM but made it invisible and uneditable; that
  was the reason to switch.
- No layer decomposition of SEGM: one editable representation. SEGM
  and XPOSTAG are position-aligned sequences over one morpheme
  analysis; XPOS cannot regenerate SEGM, SEGM already contains cf, gw
  and sense, and SEGM does not segment the surface text (bracketed
  morphemes are unwritten, the lexical segment is normalised), so
  there is nothing for sub-token spans to anchor to.
- Dependencies use CoNLL-U compliant subtypes (`nsubj:erg`, `obj:abs`,
  `nsubj:abs`) as a tagset on the built-in Dependency layer; no custom
  relation layer, exports stay UD-valid.
- Sentence unit: line-anchored sentences inside INCEpTION only (TSV
  transport). The CoNLL-U transport payload keeps the whole text as
  one sentence because CoNLL-U forbids heads outside the sentence and
  CDLI heads cross lines. The bridge maps via the word IDs either way.
- Linguistic sentence segmentation (EPP, 2026-08-24) is annotation,
  not file structure: Ur III administrative texts are essentially one
  sentence per text, literature is not, sentences do not align with
  lines, and ATF has no sentence marker. CDLI-CoNLL therefore gains no
  blank-line convention (the format contract stays frozen; blank lines
  remain normalisation noise); the marker lives in MISC, see the
  section below. Nothing is numbered: humans mark boundaries, scripts
  count.
- Commodity, Predicate and SemArg layers are deferred (schema v1 is
  frozen).

## WebAnno TSV 3.3 emitted on import (bridge -> INCEpTION)

Layer schema v1. The project must define exactly these layers
(docs/LAYERS.md); TSV headers hard-bind fully qualified type names, so
layer configuration is infrastructure, not UI clicking.

| Layer | Kind | Features | Canonical |
|---|---|---|---|
| Sentence | built-in | one per surface line | structure |
| Token | built-in | one per transliterated word | immutable |
| `webanno.custom.CDLIWord` | span, single token | `cdliId`, `segm`, `xpos`, `misc`, `cf`, `gw`, `sense` | `cdliId` locked identity; `segm`/`xpos`/`misc` canonical, editable; `cf`/`gw`/`sense` derived, locked |
| Lemma | built-in | `value` from SEGM | derived, discarded on export |
| POS | built-in | `PosValue` = XPOS, `coarseValue` = projected UPOS | derived, discarded on export |
| Dependency | built-in | `DependencyType`, `flavor` | canonical HEAD/DEPREL |

- Sentences: tokens grouped by the line part of the CDLI word ID
  (`o.1.1` -> line `o.1`); one `#Text=` line per surface line; token
  offsets are UTF-16 based and continue across sentences with one
  character for the joining newline.
- `webanno.custom.CDLIWord`: exactly one annotation per token.
  `cdliId` always present. `segm`, `xpos` and `misc` (the CDLI MISC
  column) are null when the CDLI column is `_`. `cf`, `gw` and `sense`
  are parsed from SEGM on import (cf = base of the lexical unit, gw
  and sense split on `//`); when SEGM does not parse, the raw string
  is still carried and only the derived features stay empty. Nothing
  is dropped.
- Dependency: written on the dependent token, governor by token
  position, `flavor` = `basic`; root (`HEAD` = 0) is the
  self-referencing arc WebAnno uses. Arcs cross sentences (lines), so
  the layer must allow crossing sentence boundaries. A DEPREL without
  a HEAD is not representable and is rejected at import.
- Escaping follows the reference implementation exactly: feature
  values backslash-escape the reserved characters (`\` `[` `]` `|`
  `_` `->` `;` `*`, tab and newline as `\t`/`\n`, unknown sequences
  pass through unchanged); the token text column is raw document
  text, never escaped; `#Text=` escapes only backslash and control
  characters.
- Document-level comment lines of the CDLI file do not travel through
  TSV. The export path restores them from the current CDLI source
  (they are not editable in INCEpTION under either transport).

## TSV accepted on export (INCEpTION -> bridge)

- Identity comes from `cdliId`; INCEpTION may renumber tokens.
  Lemma, POS, `cf`, `gw`, `sense` and any layers other than
  `webanno.custom.CDLIWord` and Dependency are ignored: editing a
  derived feature is inert by design.
- Rejected with a full per-line report (parks as
  `export_conversion_failed`, never auto-submits): stacked CDLI Word
  annotations; a CDLI Word annotation spanning several tokens;
  sub-token annotations; a duplicate `cdliId`; more than one
  dependency head on a token; a dependency head that matches no
  token.
- A token without a CDLI Word annotation, or with an emptied or edited
  `cdliId`, keeps its identity: the ledger holds the words as they
  were sent, tokens never change in INCEpTION, and the word at the
  same place with the same form is the same word. A deleted
  annotation counts as its fields emptied; each such word is named in
  `reader_notes` of the provenance. Without the ledger copy (an import
  recorded by an older bridge) such a token is rejected as before.
- Slot-count check, at export: for every token the round trip
  changed, the number of SEGM morpheme units must equal the number of
  dot-separated XPOSTAG labels, and SEGM must parse. Failures park
  the document with a per-token report. Tokens identical to the
  current CDLI source are not checked: about 3% of annotated corpus
  tokens predate the rule (zero-exponent labels such as `NF`, e.g.
  `zal[pass]-a` with `NF.V.PT`), and legacy documents must keep
  round-tripping untouched.

## Merge with the CDLI text at export

The ledger keeps two copies of each text, written once, when the
document is imported: the base (the CDLI text as fetched, before any
pre-annotation) and the copy as sent to INCEpTION. One record per text
and project.

At export the INCEpTION document is merged with the text as it is on
CDLI now, against the base, word by word (word ID and form) and field
by field:

| Base to INCEpTION | Base to CDLI | Result |
|---|---|---|
| same | same | base |
| changed | same | INCEpTION |
| same | changed | CDLI |
| changed to X | changed to X | X |
| changed to X | changed to Y | X, and the conflict is listed in the provenance |

- Fields: lemma (citation form and guide word), bearer, sense,
  morphology, part of speech, labels, head with its relation, and
  each MISC key. `lugal[king][-ak][-ø]` with `N.GEN.ABS` is the lemma
  `lugal[king]`, the morphology `~[-ak][-ø]`, the part of speech `N`
  and the labels `~.GEN.ABS` (`~` stands for the lexical unit). A word
  whose analysis does not split this way in all three versions is
  merged on SEGM and XPOSTAG as wholes.
- Words follow CDLI. A word added there is taken as it is. A word
  removed or read differently there loses what INCEpTION did to it,
  and the loss is listed. `changed_words_merged_at_most` (default 0)
  says how many such words a text may have and still be merged; above
  it the text parks as `source_conflict`.
- The merged file is checked again: the slot count of every word that
  differs from the CDLI text, heads that are words of the text, no
  cycle, no arc across marked sentences. A file that fails parks as
  `merged_annotation_fails_checks`.
- The provenance carries `source_drift` (the CDLI text changed since
  the import), `merge` (counts, conflicts, lost work, values removed
  in INCEpTION) and `base_recorded_late` (the ledger had no record of
  a document INCEpTION already held, so the base is the CDLI text of
  that later day).
- An import recorded by an older bridge has no copy, only a checksum.
  It is submitted as exported, flagged `source_drift` when the CDLI
  text changed with the same words, and parked as `source_conflict`
  when the words changed.

## Passes, the automated line, roles (schema v2)

- A text is sent for one pass (`POST /annotate` with `pass`), into the
  project `routing_of_the_passes` names for its language, written in
  parts (docs/LAYERS.md). A text is open in one pass at a time:
  `open_in_another_pass` until its export is delivered or held back
  (parked).
- A new click for a pass whose work was delivered or held back gives a
  fresh copy: the finished document is removed from the project and
  the text is imported again as it is on CDLI now. A delivery or hold
  belongs to the document it came from, so the fresh copy is open.
- `GET /texts/{p_number}` gives, for each project, `held` when the work
  begun at the last import was held back: `code`, the first lines of
  the report, `held_at`, `finished_by`. The site shows it on the
  artifact page.
- The language comes from the catalogue; the `#atf: lang` line counts
  only for a text whose catalogue names no language.
- Only the fields of the pass are read back (`passes.py`). A change in
  another field is left out and listed in the provenance
  (`changes_left_out_of_the_pass`). The quantities pass reads back
  only arcs labelled `nummod` or `total`.
- At export the layers of the pass leave the `#automated annotation`
  line. A line naming no layer stands for every layer: lemma, POS,
  morph, quantities, syntax, roles.
- Roles pass: the roles the site's rules give (`POST /inception/rules`)
  are shown in INCEpTION. At export `Role=` and `Frame=` are kept only
  where the person changed the value and the rules, asked again on the
  exported annotation, give something else (`roles_and_frames.py`).
- Delivery (`"submission": {"kind": "cdli"}`): the result goes to the
  site's `POST /inception/submissions` as one update waiting for
  review. A refusal by the site parks the text as `delivery_refused`.
- Webhook: INCEpTION 42.2 sends `documentState` on the topic
  DOCUMENT_STATE and names no user; with one finished annotator the
  bridge exports that person's work, with several it waits for the
  curation. A message of the topic ANNOTATION_STATE (`annotationState`,
  `annotationUser`) counts as the state `ANNOTATOR_FINISHED`, a
  trigger only where `webhook_triggers` names it. Seen on 42.2 (29 Nov
  2026): an annotator's "Finish document" sends ANNOTATION_STATE only,
  and no DOCUMENT_STATE `ANNOTATION_FINISHED` follows, so with one
  annotator per text the trigger is `ANNOTATOR_FINISHED`. A state set
  through the remote API sends no message.
- Accounts: `POST /people/{inception_user}/roles` with
  `{"roles": [...]}` (any of annotator, curator, manager) brings every
  project of the routing tables in line: curator and manager are
  granted or removed on all of them, annotator is only removed (it is
  granted text by text at the first click). The site sends it when an
  account changes. The bridge's own account is refused (409); an
  account INCEpTION does not know answers 404 `unknown_user`.
- The webhook token is written `token=<hidden>` in the request log.

## SEGM unit segmentation (normative for the slot check and cf/gw/sense)

Top-level hyphens separate units; a bracket group belongs to the
preceding base only when it is a lexical gloss (does not start with
`-`); every further bracket group is a unit of its own. Examples:
`lugal[king][-ak][-ø]` has three units; `i-ni[-b]-la[weigh]-e-a` has
six (`i`, `ni`, `[-b]`, `la[weigh]`, `e`, `a`);
`nu-[b]-la[weigh][-e][-a]` has five. The lexical unit is the first
with a base and a non-morpheme gloss; cf is its base, gw its gloss,
sense the part after `//` when present (guide words of names are the
structural `1`).

## Sentence segmentation (SentB markers)

- A sentence starts at a word whose CDLI-CoNLL MISC column carries
  `SentB=Y` as one of its `|`-separated items. The first word of a
  text starts a sentence implicitly and needs no marker.
- In INCEpTION the marker is typed into the `misc` feature of the
  CDLI Word layer, so it is annotated and curated like everything
  else; display sentences remain line-anchored regardless.
- The derived CoNLL-U export (`to_conllu(split_sentences=True)`, the
  CLI `to-conllu`) splits into real sentences when markers exist:
  a `# newdoc id = <text>` line, `# sent_id = <text>-s<n>` per
  sentence (ordinals counted by the script), sentence-local HEAD
  indices. Without markers it emits the single-sentence form. The
  transport payload into INCEpTION never splits.
- A dependency arc crossing a marked boundary means either the arc or
  the marker is wrong: the split export refuses with a per-token
  report, and `python3 -m inception_bridge check` reports it.
- Reading CoNLL-U: multi-sentence input is accepted only when it
  declares itself with `# newdoc id`; a transport export must still
  be exactly one sentence and fails loudly otherwise.

## CoNLL-U transport (legacy, kept until the TSV pilot is stable)

### CoNLL-U emitted on import (bridge -> INCEpTION)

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

### CoNLL-U accepted on export (INCEpTION -> bridge)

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
2. trailing empty fields dropped, and `_` fields beyond the seventh,
   then rows padded to 7 columns with `_`; empty interior fields become
   `_`;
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
