# Development plan: CDLI <-> INCEpTION integration (texts in and out)

Scope: get CDLI texts into INCEpTION for annotation and get finished
annotations back into the CDLI submission queue. Out of scope: the OIDC
provider (separate issue), the CDLI submission/ingest API (interim path
uses merge requests), and the lightweight web editor (separate track).

Architecture: a CDLI-side "Annotate in INCEpTION" button calls a small
stateless bridge service. The bridge imports the text into the right
INCEpTION project via the remote API (AERO) and redirects the user. On
curation finished, an INCEpTION webhook notifies the bridge, which
exports the document, converts it back to CDLI-CoNLL, reconciles with
conll-merge, and opens a submission (MR) with provenance. CoNLL-U is the
working format inside INCEpTION; CDLI-CoNLL is canonical at both
boundaries.

## Amendments to the original plan

1. The conversion layer is a rewrite, not a wrapper. The existing
   CDLI-CoNLL-to-CoNLLU-Converter swallows all conversion errors
   (`except: pass`), extracts broken lemmas (`b]` from
   `i-ni[-b]-la[weigh]-e-a`), picks UPOS from an unordered set
   (nondeterministic), discards the hierarchical word IDs, truncates
   XPOS to the first tag, and does not emit valid CoNLL-U. Its
   `mapping.json` tables are kept as the source of the UPOS/FEATS
   projection; the tool itself is untouched.
2. Line boundaries are not CoNLL-U comment lines. Comments cannot
   appear inside a sentence, and heads cross surface lines, so the
   whole text is one sentence and `CdliId=` (surface.line.word) carries
   the line structure. See CONVENTIONS.md.
3. SEGM decision made: canonical SEGM lives in MISC `Segm=`
   (percent-escaped); LEMMA is a derived citation-form projection,
   discarded on export.
4. FEATS normalisation: legacy "Verb Form" becomes UD-style `VerbForm`;
   features are emitted in sorted order.
5. Root convention: HEAD `0` is accepted and preserved (the legacy
   corpus never uses it, new annotations may).
6. The initial golden corpus is the 4 clean texts from the legacy
   converter's resources; 3 of the 7 turned out to be corrupt (shifted
   or duplicated columns, duplicate word IDs) and now serve as
   fail-loudly fixtures in `tests/data/invalid/`. Growing the corpus to
   10-15 texts (Akkadian, bilinguals, lexical) from the data repo is
   still owed and should happen before the pilot.
7. Texts without a stored annotation are not refused: the bridge falls
   back to the ATF and builds a skeleton CDLI-CoNLL (FORM column only,
   everything else "_") using the atf2conll-convertor ID rules, so
   annotation campaigns can start from bare transliterations. Only
   artifacts with no inscription at all are refused
   (`no_inscription`), and the CDLI-side button is hidden for those.

## Phase 0: Foundations and conventions (2-3 days) - DONE except instance config

- [x] Conventions document: `docs/CONVENTIONS.md`.
- [x] Identity mapping table format: decided in Phase 2 config
      (CDLI username -> INCEpTION username table read by the bridge).
- [x] `remote-api.enabled=true` in both settings.properties (dev and
      gea). Still manual: create the `bridge-service` account with
      ROLE_REMOTE in the admin UI; webhooks are a Phase 4 property.
- [ ] Confirm the deep-link URL format against the running instance
      (bridge default `{url}/p/{project_id}/annotate/{document_id}` is
      config-overridable via `deep_link_template`).
- [ ] Create the two default projects (Sumerian, Akkadian) with layers,
      tagsets, guideline links.

Exit: conventions doc merged; both projects exist; a manually imported
CoNLL-U file annotates correctly.

## Phase 1: Conversion layer (1 week) - DONE

- [x] `inception_bridge` package (stdlib-only, Python >= 3.10):
      `cdli_conll.py` (canonical parse/serialize),
      `convert.py` (to_conllu/from_conllu keyed on CdliId),
      `projection.py` (derived LEMMA/UPOS/FEATS from mapping.json).
- [x] Round-trip golden tests: CDLI-CoNLL -> CoNLL-U -> CDLI-CoNLL
      byte-identical against the canonical serialisation; INCEpTION
      quirk tests (renumbering, extra MISC attrs); escaping tests.
- [x] Fail-loudly behaviour with full per-line reports
      (`ConversionError.issues`); corrupt real files as fixtures.
- [x] CLI for manual testing: `python3 -m inception_bridge
      {to-conllu,from-conllu,roundtrip} FILE`.
- [ ] Wire tests into CI.
- [ ] Extend golden corpus to 10-15 texts incl. Akkadian (see
      amendment 6).

Exit: round-trip tests green; conversion report format in place.

## Phase 2: Bridge service, import path (1 week) - CODE DONE

Stateless service (stdlib-only Python, same package as Phase 1);
config: `config.example.json` + `users.example.tsv` (identity mapping),
secrets via environment variables.

- [x] `POST /annotate` (P-number, CDLI username), implementing:
      unknown user -> friendly 404 `unknown_user`; language routing
      from artifact JSON (`routing` table on language name /
      protocol_code / inline_code, bilinguals resolved by
      `language_priority` + log); ANNOTATOR grant via AERO; duplicate
      check against ledger and against the project's documents (adopts
      documents the ledger lost); CDLI-CoNLL pulled via Accept
      `text/x-cdli-conll`, converted (Phase 1), imported via AERO;
      ledger row with sha256 source checksum; deep link returned.
      Distinct error codes: `bad_p_number`, `unknown_user`,
      `artifact_not_found`, `no_annotation` (409, text not
      pre-annotated), `unsupported_language`, `conversion_failed`
      (with per-line report), `backend_error`.
- [x] `GET /texts/{p}` ledger status (for the Phase 3 button),
      `GET /health`; API key on everything but /health via `X-Api-Key`
      (key held by the CDLI framework, env-injected).
- [x] Ledger: sqlite `imports` table, UNIQUE(p_number, project),
      upsert on re-import.
- [x] Tests (21 new): full flow, dedupe, adoption, every error code,
      routing rules, ledger/config loading, plus real-HTTP end-to-end
      against the stdlib server with fake AERO/CDLI transports.
- [ ] Verify AERO permissions endpoint shape and deep-link format
      against the pinned INCEpTION version (integration pass on the
      dev docker instance; both are isolated behind AeroClient and
      config).
- [ ] Deploy unit (compose service or systemd) for the bridge.

Run: `BRIDGE_API_KEY=... INCEPTION_BRIDGE_PASSWORD=... \
python3 -m inception_bridge.server config.json`

Exit: curl the endpoint, land in an open INCEpTION editor on the right
text as a freshly added member.

## Phase 3: CDLI-side button (2-3 days) - CODE DONE

- [x] "Annotate in INCEpTION" button on the artifact page
      (templates/Artifacts/view.php): logged-in users only, hidden when
      the bridge is unconfigured or the artifact has neither ATF nor
      annotation; CSRF-protected POST.
- [x] POST /artifacts/{id}/annotate (ArtifactsController::annotate):
      calls the bridge via src/Service/InceptionBridge.php (API key
      server-side only, browsers never reach the bridge), redirects to
      the INCEpTION deep link on success, returns to the artifact page
      with a flash message per error code (unknown user with account
      instructions, unsupported language, conversion problems, bridge
      down).
- [x] Config: InceptionBridge block in config/app.php from
      INCEPTION_BRIDGE_URL / INCEPTION_BRIDGE_API_KEY (dev/.env).
- [x] Identity mapping moved into the database: `inception_username`
      column on users (config/schema/inception_username.sql, unique,
      NULL = not linked), edited in Admin > Users > Edit and shown on
      the admin user view. The annotate flow reads it fresh from the
      users table and sends it to the bridge as `inception_user`;
      users without a link get the flash message before the bridge is
      even called. The bridge accepts the explicit value and keeps
      users.tsv only as an optional fallback (file may be absent);
      with OIDC later, both disappear.
- [ ] Optional: "already in project X" state from GET /texts/{p}
      instead of the button label (deferred; the bridge answers
      "existing" with the same deep link, which covers the flow).

Exit: a listed annotator goes from artifact page to annotating in under
10 seconds.

## Phase 4: Bridge service, export path (1-1.5 weeks) - CODE DONE

- [x] POST /webhook receiver for DOCUMENT_STATE notifications
      (export_service.py). Auth: X-Api-Key or `?token=` (INCEpTION's
      hook config carries a URL but no custom headers; token from
      BRIDGE_WEBHOOK_TOKEN). Trigger states configurable per project
      via `webhook_triggers`: default CURATION_FINISHED;
      ANNOTATION_FINISHED exports that annotator's document for
      per-annotator campaigns.
- [x] Export via the AERO curation/annotation endpoints, convert back
      with from_conllu (keyed on CdliId), provenance attached:
      annotators with CDLI usernames via the reverse identity map,
      import revision/checksum/source kind, curation event.
- [x] Reconciliation against the current CDLI source (same
      annotation-or-ATF-skeleton logic as import): checksum unchanged
      is clean; changed with identical tokenisation (word IDs + forms)
      submits flagged `source_drift`; changed tokenisation parks as
      `source_conflict` with a positional report; broken exports park
      as `export_conversion_failed`. Parked items are never
      auto-submitted. (Deviation from the original plan: this is a
      checksum + tokenisation comparison in the bridge, not the Java
      conll-merge tool; submissions land as reviewable diffs anyway,
      and conll-merge can replace `_reconcile` later if token-level
      merging of diverged sources is ever wanted.)
- [x] Schema v2, first step (27 Nov 2026, branch `feature/layers-v2`):
      the ledger keeps one record per text and project, with the text
      as fetched and as sent; the export merges field by field with
      the CDLI text of the moment against that base
      (three_way_merge.py, word_parts.py), checks the merged file and
      lists conflicts in the provenance; the TSV reader keeps the
      identity of a word whose annotation was deleted or whose ID was
      edited. `_reconcile` stays for imports recorded without a copy.
      See "Merge with the CDLI text at export" in docs/CONVENTIONS.md.
      Also: a project role listed one entry per role (INCEpTION 42.2)
      is recognised, so the annotator role is granted once; the ledger
      remembers which CDLI account asked under which INCEpTION name,
      so people linked only in the CDLI users table are credited.
- [x] Submission behind one interface (submitter.py):
      DirectorySubmitter (default: per-submission dir with .conll +
      provenance.json, credential-free) and GitHubSubmitter (branch,
      commit, pull request on the data repo via REST; bot token from
      BRIDGE_GITHUB_TOKEN; attribution in the PR body). Repo, branch
      and path are config; the future ingest API is one more adapter.
- [x] Idempotency: event key hashes project, document, state and
      timestamp; duplicate deliveries answer `duplicate` and cannot
      double-submit. Submissions table in the ledger records
      submitted/parked rows with detail JSON.
- [x] GET /submissions (`?status=parked`) for monitoring and as the
      data source for the queue-side reviewer flag (CDLI review UI
      integration is Phase 5 material).
- [x] Tests (13 new): clean flow, curator edits flowing through,
      duplicate deliveries, second curation round, ignored states,
      unknown documents, conflict parked, SEGM-only drift submitted
      with flag, broken export parked, per-annotator export, GitHub
      call sequence, webhook auth over real HTTP.
- [ ] Enable the webhook lines in the deployed settings.properties
      (committed files carry commented templates; the token must not
      be committed).
- [ ] Confirm the AERO curation-export endpoint shape against the
      pinned INCEpTION version (same caveat as the Phase 2 items).

Exit: finishing curation produces a reviewable submission with clean
diff and correct attribution, no manual steps.

## Phase 5: Pilot and hardening (1-2 weeks elapsed)

One small text group per language, 2-3 annotators; one-page quick-start;
monitoring (bridge logs, failed-conversion alerts, webhook delivery
checks); evidence-based go/no-go on a native CDLI-CoNLL format plugin.

Exit: pilot texts merged through the full loop; format-plugin decision
notes.

## Phase 6: WebAnno TSV transport (schema v1) - CODE DONE

Decided 2026-08-01 after the Augsburg meeting (see
docs/CONVENTIONS.md, Decisions): transport switches from CoNLL-U to
WebAnno TSV 3.3 so SEGM, XPOS and MISC become editable, curatable
layer features instead of invisible MISC attributes. Storage stays
CDLI-CoNLL; no layer decomposition of SEGM; Commodity/Predicate/
SemArg deferred.

- [x] `webanno_tsv.py`: TSV 3.3 writer and reader (line-anchored
      sentences, `webanno.custom.CDLIWord` span layer, built-in
      Lemma/POS as derived projections, Dependency with root
      self-loop and cross-sentence arcs, reserved-character
      escaping, UTF-16 offsets). Reader keys on `cdliId`, ignores
      unknown layers, and fails loudly on stacked, multi-token and
      sub-token annotations.
- [x] `segm.py`: SEGM unit segmentation, derived cf/gw/sense, and
      the export-time slot-count check. The check gates only tokens
      the round trip changed: a corpus scan (47k annotated tokens)
      showed about 3% pre-existing mismatches, dominated by
      zero-exponent labels (`NF`), which must keep round-tripping
      untouched.
- [x] `formats.py` dispatch behind the existing `document_format`
      switch (`ctsv3` / `conllu`); the CoNLL-U path stays alive
      until the TSV pilot is stable. Documents import as
      `P######.tsv`.
- [x] Export path: document comments restored from the current CDLI
      source (TSV cannot carry them), slot check before
      reconciliation, everything else unchanged (ledger, webhook,
      idempotency, parking, submitters).
- [x] Golden corpus extended (damaged, multi-column, near-empty,
      Akkadian, reserved characters, literary cross-line heads) and
      both transports round-trip byte-identically over all of it.
- [ ] Project layer configuration applied and templated
      (docs/LAYERS.md), pilot documents re-imported as TSV, CAS JSON
      one-off diagnostic.

Exit: pilot annotates SEGM/XPOS as layer features in the browser and
a curated TSV export lands in the submission queue unchanged except
for the edits.

## Deferred / follow-on

OIDC (retires the mapping table), ingest API (one adapter swap), format
plugin (only if XPOS-as-string editing hurts), lightweight editor
(separate plan), project moves (admin script via AERO), retiring the
CoNLL-U transport after the TSV pilot, zero-exponent label allowlist
for the slot check if strict checking of unedited tokens is ever
wanted.

## Risks

| Risk | Mitigation |
| --- | --- |
| Round-trip loss between formats | Golden byte-identical tests (Phase 1) before any UI work |
| ATF changes during annotation | Ledger revision + conll-merge at export; conflicts parked |
| INCEpTION upgrades changing AERO/webhooks | Pin instance version for pilot; integration tests on staging |
| Duplicate/lost webhook deliveries | Idempotent submissions keyed on document + curation timestamp |
| Unknown users hitting the button | Graceful message pre-OIDC |
| Corrupt legacy CDLI-CoNLL files | Fail-loudly reports (seen: 3 of 7 legacy sample files corrupt) |

## Effort

Roughly 4-5 development weeks for one developer comfortable with the
CDLI codebase, plus pilot elapsed time. Critical path: Phase 1 ->
Phase 2 -> Phase 4. Phases 2 and 3 can overlap with two people.
