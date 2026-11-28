# INCEpTION project layer configuration (schema v1)

The TSV transport hard-binds fully qualified UIMA type names, so every
routed project (`sumerian---default`, `akkadian---default`, ...) must
carry an identical layer configuration. Configure it once, export the
project as a template, and version that export next to this file;
re-apply the template for new projects instead of clicking layers
together in the UI. Drift between projects breaks TSV parsing.

## Custom layer: CDLI Word

Create under Project Settings > Layers:

- Name: `CDLI Word`; technical name must come out as
  `webanno.custom.CDLIWord` (INCEpTION derives it from the name; check
  it before saving, it cannot be changed later).
- Type: Span. Granularity/anchoring: single token, no stacking
  allowed, no crossing sentence boundaries.
- Features, all of type Primitive: string (create in this order so new
  projects match):
  1. `cdliId`: the hierarchical CDLI word ID (`o.1.1`). Identity,
     never edited. INCEpTION 42.2 has no read-only feature; the bridge
     puts an emptied or edited ID back from the words as they were
     sent (docs/CONVENTIONS.md), so edits cannot corrupt data.
  2. `segm`: the full SEGM string. Editable, canonical.
  3. `xpos`: the full templatic morphology string. Editable,
     canonical. The bridge checks at export that edited tokens keep
     SEGM units aligned with XPOS labels (docs/CONVENTIONS.md).
  4. `misc`: the CDLI MISC column. Editable, canonical, usually
     empty.
  5. `cf`, `gw`, `sense`: derived from SEGM on import for display,
     search and recommenders. Lock or hide them if possible; edits
     are inert (the bridge ignores them on export) but confusing.

## Built-in layers

- Lemma (`value`) and Part of speech (`PosValue`, `coarseValue`):
  populated by the bridge as derived projections, ignored on export.
  Leave enabled for display and recommenders.
- Dependency (`DependencyType`, `flavor`): canonical. Enable
  "allow crossing sentence boundaries": sentences are surface lines
  and CDLI heads routinely cross lines (P100065 o.1.3 -> o.3.1).
  Attach the dependency tagset with the CoNLL-U compliant subtypes
  (`nsubj:erg`, `obj:abs`, `nsubj:abs`, ...).
- Tagsets for POS (templatic morphology labels) and Dependency come
  from CDLI's controlled vocabularies; keep them synchronised with
  the dictionary module exports.

## Pilot checklist for this configuration

- [ ] Confirm the built-in Dependency layer accepts the
      cross-sentence flag in the pinned INCEpTION version, and that a
      cross-sentence arc survives a TSV export/import cycle.
- [ ] Confirm per-feature read-only is available for `cdliId`, `cf`,
      `gw`, `sense`; otherwise note in the annotator quick-start that
      they are display-only.
- [ ] Export the project template with these layers and commit it
      next to this file.
- [ ] Re-import the pilot documents on the TSV transport (delete the
      old `.conllu` documents first; the ledger re-records on
      re-import).
- [ ] One-off diagnostic: export the same document as UIMA CAS JSON
      and diff against the TSV to see what TSV drops.

# Layer schema v2: the word in parts, one project per pass

Projects of schema v2 are made from the versioned templates by the
bridge itself; nobody clicks layers together:

```sh
export INCEPTION_PROJECT_MANAGERS="first-account,second-account"
export INCEPTION_LOOKUP_KEY="<the key the site and the bridge share>"
python3 -m inception_bridge project-archive \
  project-template/sumerian---default.json -o project.zip \
  --pass words --lookup https://<site>/inception/lookup
```

`--pass` is one of words, quantities, morphology, syntax, roles
(`inception_bridge/passes.py`); `--parts` in its place makes a project
with every field open. The project is named after the language of the
template and the pass ("Sumerian - words").

## What the INCEpTION instance needs

- `annotation.feature-support.lookup.enabled=true` in
  `settings.properties`. Without it INCEpTION takes a project with
  lookup fields, answers 200, and drops those fields; the first
  document then fails ("does not contain a feature called [bearer]").
  Tried on 42.2, 28 Nov 2026.
- For the export: a webhook on the topic `DOCUMENT_STATE`
  (`webhooks.globalHooks[0].url`, `.topics[0]`, `.enabled`).

## Layers

- `webanno.custom.CDLIComputed` (span, single token, read-only):
  `cdliId`. The reader takes the identity of a word from the words as
  the ledger sent them; this layer shows it.
- `webanno.custom.CDLIWord` (span, single token): `lemma` (entry and
  sense as one pair, `dab[seize//take_charge_of]`; for a name its
  key), `bearer`, `morph` (`~` stands for the lemma), `pos`, `labels`
  (`~` stands for the part of speech), `lang`, `sentStart`, `person`,
  `role`, `frame`, `misc` (MISC items with no field of their own).
  `lemma`, `bearer` and `person` are lookup lists when `--lookup` is
  given, typed fields otherwise.
- In the project of a pass the fields of the other passes are
  switched off and left out of the labels. INCEpTION still exports
  them; the bridge reads back the fields of the pass only.
- Dependency can be edited in the syntax and quantities passes and is
  read-only in the others. The built-in Lemma and POS layers are
  read-only and show what the pass cannot edit.
- Chunk, Coreference, NamedEntity, SurfaceForm, SofaChange,
  MorphologicalFeatures, SemPred and SemArg are switched off.

A word whose SEGM does not parse goes whole into `morph`, with no `~`
and no lemma, and comes back as it went. A word whose SEGM parses but
whose slots and labels differ in number has its lemma in `lemma` and
its whole XPOSTAG in `labels`.
