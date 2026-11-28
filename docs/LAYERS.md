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
     never edited. Mark read-only if the INCEpTION version supports
     it; either way the bridge parks a document whose IDs no longer
     match the source (reconciliation), so edits cannot corrupt data.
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
