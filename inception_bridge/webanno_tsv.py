"""CDLI-CoNLL <-> WebAnno TSV 3.3 conversion (transport schema v1).

TSV makes every annotation dimension a first-class layer, which is the
point of the switch: SEGM and XPOS were invisible MISC attributes in
the CoNLL-U transport and become editable, curatable features here.

Layer schema v1 (docs/CONVENTIONS.md):

* Sentence: one per surface line (tokens grouped by the line part of
  the CDLI word ID, ``o.1.1`` -> line ``o.1``);
* Token: one per transliterated word;
* ``webanno.custom.CDLIWord`` span, token-anchored: ``cdliId`` (locked
  identity), ``segm`` and ``xpos`` (canonical, editable), ``misc``
  (canonical, the CDLI MISC column), ``cf``/``gw``/``sense`` (derived
  from segm for display and recommenders, discarded on export);
* built-in Lemma and POS: derived projections, discarded on export;
* built-in Dependency: canonical HEAD/DEPREL, cross-line arcs allowed,
  root as the self-referencing arc WebAnno uses.

The writer emits a constrained subset: single-token spans, no
stacking. The reader tolerates INCEpTION's renumbering and added
layers, and fails loudly (full per-line report) on anything CDLI-CoNLL
cannot represent: stacked or multi-token CDLI Word or Dependency
annotations, sub-token annotations, a token without a cdliId.

Given the words as they were sent, the reader keeps the identity of a
word whose CDLI Word annotation was deleted and of a word whose
``cdliId`` was emptied or edited: tokens never change in INCEpTION, so
the word at the same place with the same form is the same word.

Document-level comment lines from the CDLI source do not travel
through TSV; the export path restores them from the current source.
"""

from __future__ import annotations

import re

from .cdli_conll import ConversionError, Document, Issue, Token
from .projection import lemma_of, upos_of
from .segm import derived_features

FORMAT_LINE = "#FORMAT=WebAnno TSV 3.3"

POS_TYPE = "de.tudarmstadt.ukp.dkpro.core.api.lexmorph.type.pos.POS"
LEMMA_TYPE = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Lemma"
DEPENDENCY_TYPE = ("de.tudarmstadt.ukp.dkpro.core.api.syntax.type"
                   ".dependency.Dependency")
CDLI_WORD_TYPE = "webanno.custom.CDLIWord"
CDLI_WORD_FEATURES = ("cdliId", "cf", "gw", "misc", "segm", "sense",
                      "xpos")

HEADER_LINES = (
    FORMAT_LINE,
    f"#T_SP={POS_TYPE}|PosValue|coarseValue",
    f"#T_SP={LEMMA_TYPE}|value",
    f"#T_SP={CDLI_WORD_TYPE}|" + "|".join(CDLI_WORD_FEATURES),
    f"#T_RL={DEPENDENCY_TYPE}|DependencyType|flavor|BT_{POS_TYPE}",
)

# Reserved characters of the TSV format, escaped exactly like the
# reference implementation (Escaping.java): "->" escapes as one unit,
# tab and newline as the letter sequences \t and \n, and unknown
# backslash sequences pass through untouched on the way back.
_ESCAPES = [("\\", "\\\\"), ("[", "\\["), ("]", "\\]"), ("|", "\\|"),
            ("_", "\\_"), ("->", "\\->"), (";", "\\;"), ("\t", "\\t"),
            ("\n", "\\n"), ("*", "\\*")]
_UNESCAPED = {"\\": "\\", "[": "[", "]": "]", "|": "|", "_": "_",
              ";": ";", "*": "*", "t": "\t", "n": "\n"}


def escape_value(value: str) -> str:
    for plain, escaped in _ESCAPES:
        value = value.replace(plain, escaped)
    return value


def unescape_value(value: str) -> str:
    out = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            if value[i + 1:i + 3] == "->":
                out.append("->")
                i += 3
                continue
            if value[i + 1] in _UNESCAPED:
                out.append(_UNESCAPED[value[i + 1]])
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def escape_text(text: str) -> str:
    """#Text= line escaping: backslash and control characters only,
    like the reference implementation's escapeText."""
    text = text.replace("\\", "\\\\")
    return text.replace("\t", "\\t").replace("\n", "\\n") \
               .replace("\r", "\\r").replace("\f", "\\f")


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-be")) // 2


def line_key(cdli_id: str) -> str:
    """The surface-line part of a word ID (o.1.1 -> o.1)."""
    return cdli_id.rsplit(".", 1)[0] if "." in cdli_id else cdli_id


# -- writer ----------------------------------------------------------


def to_tsv(doc: Document) -> str:
    issues = [
        Issue(0, f"{tok.cdli_id}: DEPREL {tok.deprel!r} without a HEAD "
              "cannot be represented as a dependency arc")
        for tok in doc.tokens if tok.head == "_" and tok.deprel != "_"]
    if issues:
        raise ConversionError(doc.text_id, issues)

    sentences: list[list[Token]] = []
    for token in doc.tokens:
        if sentences and line_key(sentences[-1][-1].cdli_id) \
                == line_key(token.cdli_id):
            sentences[-1].append(token)
        else:
            sentences.append([token])

    position: dict[str, str] = {}
    for sent_no, sentence in enumerate(sentences, start=1):
        for tok_no, token in enumerate(sentence, start=1):
            position[token.cdli_id] = f"{sent_no}-{tok_no}"

    in_dependency = {tok.cdli_id for tok in doc.tokens
                     if tok.head != "_"}
    in_dependency |= {tok.head for tok in doc.tokens
                      if tok.head not in ("_", "0")}

    lines = list(HEADER_LINES) + ["", ""]
    offset = 0
    for sent_no, sentence in enumerate(sentences, start=1):
        if sent_no > 1:
            lines.append("")
            offset += 1  # the newline joining sentence texts
        lines.append("#Text="
                     + escape_text(" ".join(t.form for t in sentence)))
        for tok_no, token in enumerate(sentence, start=1):
            begin = offset
            end = begin + _utf16_len(token.form)
            offset = end + 1  # the space joining token forms
            lines.append(_row(token, f"{sent_no}-{tok_no}",
                              begin, end, position, in_dependency))
        offset -= 1  # no space after the last token of a sentence
    return "\n".join(lines) + "\n"


def _optional(value: str) -> str:
    """A nullable feature cell: null when the column is unannotated."""
    return escape_value(value) if value not in ("_", "") else "*"


def _row(token: Token, tsv_id: str, begin: int, end: int,
         position: dict[str, str], in_dependency: set[str]) -> str:
    if token.xpos != "_" or token.cdli_id in in_dependency:
        pos_cells = [_optional(token.xpos),
                     _optional(upos_of(token.xpos))]
    else:
        pos_cells = ["_", "_"]

    lemma = lemma_of(token.segm)
    lemma_cells = [escape_value(lemma)] if lemma != "_" else ["_"]

    cf, gw, sense = derived_features(token.segm)
    word_cells = [
        escape_value(token.cdli_id),
        _optional(cf), _optional(gw), _optional(token.misc),
        _optional(token.segm), _optional(sense), _optional(token.xpos)]

    if token.head == "_":
        dependency_cells = ["_", "_", "_"]
    else:
        governor = tsv_id if token.head == "0" \
            else position[token.head]
        dependency_cells = [_optional(token.deprel), "basic", governor]

    # the token text column is raw document text, never escaped,
    # exactly like the reference serializer
    cells = [tsv_id, f"{begin}-{end}", token.form]
    cells += pos_cells + lemma_cells + word_cells + dependency_cells
    return "\t".join(cells) + "\t"


# -- reader ----------------------------------------------------------


class _Layer:
    def __init__(self, kind: str, declaration: str):
        parts = declaration.split("|")
        self.kind = kind
        self.type_name = parts[0]
        self.features = parts[1:]
        self.first_column = 0
        if kind == "RL":
            # last entry is the BT_ base type, replaced by the
            # governor position column
            self.column_count = len(self.features)
            self.features = self.features[:-1]
        else:
            self.column_count = sum(
                2 if f.startswith("ROLE_") else 1
                for f in self.features)

    def feature_column(self, name: str) -> int | None:
        column = self.first_column
        for feature in self.features:
            if feature == name:
                return column
            column += 2 if feature.startswith("ROLE_") else 1
        return None


def _split_stacked(cell: str) -> list[str]:
    values: list[str] = []
    current = ""
    escaped = False
    for ch in cell:
        if escaped:
            current += "\\" + ch
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "|":
            values.append(current)
            current = ""
        else:
            current += ch
    if escaped:
        current += "\\"
    values.append(current)
    return values


_DISAMBIGUATION = re.compile(r"\[(\d+(?:_\d+)?)\]$")


def _strip_disambiguation(value: str) -> tuple[str, str | None]:
    match = _DISAMBIGUATION.search(value)
    if match:
        prefix = value[:match.start()]
        backslashes = len(prefix) - len(prefix.rstrip("\\"))
        if backslashes % 2 == 0:  # the bracket is not escaped
            return prefix, match.group(1)
    return value, None


def _feature_value(raw: str) -> str:
    """Canonical column value of a nullable feature cell."""
    value, _ = _strip_disambiguation(raw)
    return "_" if value in ("*", "_") else unescape_value(value)


def from_tsv(text: str, text_id: str,
             source: str = "<string>",
             words_as_sent: list[tuple[str, str]] | None = None
             ) -> Document:
    """Rebuild a CDLI-CoNLL Document from an INCEpTION TSV export.

    ``words_as_sent`` lists the (word ID, form) pairs of the document
    as INCEpTION received it, in order. Tokens never change in
    INCEpTION, so the word at the same place with the same form gives
    back the identity of a word whose CDLI Word annotation was deleted
    or whose ``cdliId`` was emptied or edited. Without the list such a
    word is an issue, as before.
    """
    issues: list[Issue] = []
    words_without_annotation: list[str] = []
    reader_notes: list[str] = []
    place_among_the_words = -1

    layers: list[_Layer] = []
    body_start = 0
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\n")
        if line.startswith("#T_SP="):
            layers.append(_Layer("SP", line[len("#T_SP="):]))
        elif line.startswith("#T_CH="):
            layers.append(_Layer("CH", line[len("#T_CH="):]))
        elif line.startswith("#T_RL="):
            layers.append(_Layer("RL", line[len("#T_RL="):]))
        elif line.startswith("#FORMAT="):
            pass
        elif not line.strip():
            body_start = line_no
            break

    column = 3  # after id, offsets, form
    for layer in layers:
        layer.first_column = column
        column += layer.column_count
    total_columns = column

    word_layer = next((l for l in layers
                       if l.type_name == CDLI_WORD_TYPE), None)
    if word_layer is None:
        raise ConversionError(source, [Issue(
            0, f"no {CDLI_WORD_TYPE} layer in the TSV header; the "
            "document did not come from this bridge")])
    word_columns = {name: word_layer.feature_column(name)
                    for name in ("cdliId", "segm", "xpos", "misc")}
    missing = sorted(name for name, index in word_columns.items()
                     if index is None)
    if missing:
        # a vanished canonical feature would silently wipe its CDLI
        # column on submission; refuse instead
        raise ConversionError(source, [Issue(
            0, f"{CDLI_WORD_TYPE} layer lacks the canonical "
            f"feature(s) {', '.join(missing)}; the project layer "
            "configuration no longer matches docs/LAYERS.md")])

    # INCEpTION declares only layers that carry annotations, so a
    # document without arcs has no Dependency entry; that means "no
    # dependencies", not an error. The export flow separately parks a
    # document whose source had arcs but whose export lost them all.
    dependency_layer = next(
        (l for l in layers
         if l.kind == "RL" and l.type_name == DEPENDENCY_TYPE), None)

    tokens: list[Token] = []
    cdli_of_position: dict[str, str] = {}
    seen_cdli_ids: set[str] = set()
    pending_heads: list[tuple[int, Token, str]] = []
    word_span_positions: dict[str, str] = {}

    for line_no, raw in enumerate(text.splitlines(), start=1):
        if line_no <= body_start or not raw.strip() \
                or raw.startswith("#"):
            continue
        cells = raw.split("\t")
        while cells and cells[-1] == "":
            cells.pop()
        if len(cells) < 3:
            issues.append(Issue(line_no, f"malformed row: {raw!r}"))
            continue
        tsv_id = cells[0]
        if "." in tsv_id:
            issues.append(Issue(
                line_no, f"sub-token annotation {tsv_id} cannot be "
                "represented in CDLI-CoNLL"))
            continue
        if len(cells) != total_columns:
            issues.append(Issue(
                line_no, f"{len(cells)} columns, expected "
                f"{total_columns} from the header"))
            continue
        form = cells[2]  # raw document text, like the reference
        place_among_the_words += 1
        word_as_sent = None
        if words_as_sent is not None \
                and place_among_the_words < len(words_as_sent) \
                and words_as_sent[place_among_the_words][1] == form:
            word_as_sent = words_as_sent[place_among_the_words][0]

        raw_word = cells[word_columns["cdliId"]]
        annotation_was_deleted = raw_word == "_"
        if annotation_was_deleted:
            if word_as_sent is None:
                issues.append(Issue(
                    line_no, f"token {tsv_id} ({form!r}) has no CDLI "
                    "Word annotation; cannot map back to CDLI-CoNLL"))
                continue
            cdli_id = word_as_sent
            words_without_annotation.append(cdli_id)
            reader_notes.append(
                f"{cdli_id} {form}: the CDLI Word annotation was "
                "deleted in INCEpTION")
        else:
            stacked = _split_stacked(raw_word)
            if len(stacked) > 1:
                issues.append(Issue(
                    line_no, f"token {tsv_id} has {len(stacked)} "
                    "stacked CDLI Word annotations; only one is "
                    "representable"))
                continue
            value, span_id = _strip_disambiguation(stacked[0])
            if span_id is not None:
                other = word_span_positions.get(span_id)
                if other is not None and other != tsv_id:
                    issues.append(Issue(
                        line_no, f"CDLI Word annotation spans tokens "
                        f"{other} and {tsv_id}; multi-token words are "
                        "not representable"))
                    continue
                word_span_positions[span_id] = tsv_id
            cdli_id = unescape_value(value) if value != "*" else ""
            if word_as_sent is not None and cdli_id != word_as_sent:
                reader_notes.append(
                    f"{word_as_sent} {form}: cdliId was "
                    + (f"changed to {cdli_id!r}" if cdli_id
                       else "emptied")
                    + " in INCEpTION; the ID as sent is kept")
                cdli_id = word_as_sent
            if not cdli_id:
                issues.append(Issue(
                    line_no, f"token {tsv_id} ({form!r}) has an empty "
                    "cdliId"))
                continue
        if cdli_id in seen_cdli_ids:
            issues.append(Issue(
                line_no, f"duplicate cdliId {cdli_id!r}"))
            continue
        seen_cdli_ids.add(cdli_id)

        def word_feature(name: str) -> str:
            index = word_columns[name]
            if index is None or annotation_was_deleted:
                return "_"
            values = _split_stacked(cells[index])
            return _feature_value(values[0])

        token = Token(
            cdli_id=cdli_id, form=form,
            segm=word_feature("segm"), xpos=word_feature("xpos"),
            misc=word_feature("misc"))
        cdli_of_position[tsv_id] = cdli_id
        tokens.append(token)

        if dependency_layer is not None:
            governor_cell = cells[dependency_layer.first_column
                                  + dependency_layer.column_count - 1]
            if governor_cell != "_":
                arcs = _split_stacked(governor_cell)
                if len(arcs) > 1:
                    issues.append(Issue(
                        line_no, f"token {tsv_id} has {len(arcs)} "
                        "dependency heads; only one is representable"))
                    continue
                governor, _ = _strip_disambiguation(arcs[0])
                type_column = dependency_layer.feature_column(
                    "DependencyType")
                deprel = "_"
                if type_column is not None:
                    deprel = _feature_value(
                        _split_stacked(cells[type_column])[0])
                token.deprel = deprel
                if governor == tsv_id:
                    token.head = "0"
                else:
                    pending_heads.append((line_no, token, governor))

    for line_no, token, governor in pending_heads:
        if governor in cdli_of_position:
            token.head = cdli_of_position[governor]
        else:
            issues.append(Issue(
                line_no, f"{token.cdli_id}: dependency head "
                f"{governor!r} does not match any token"))

    if not tokens and not issues:
        issues.append(Issue(0, "no token rows found"))
    if issues:
        raise ConversionError(source, issues)
    return Document(text_id=text_id, tokens=tokens,
                    words_without_annotation=words_without_annotation,
                    reader_notes=reader_notes)
