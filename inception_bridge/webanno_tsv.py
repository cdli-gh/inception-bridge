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
from .word_parts import (PLACE_OF_THE_LEXICAL_UNIT, SENSE_SEPARATOR,
                         WordParts, assemble_word, split_word)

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

# Layer schema v2: the word in parts. The word ID sits on a layer of
# its own, which the project keeps read-only.
SCHEMA_OF_THE_WHOLE_WORD = 1
SCHEMA_OF_THE_WORD_IN_PARTS = 2
CDLI_COMPUTED_TYPE = "webanno.custom.CDLIComputed"
CDLI_COMPUTED_FEATURES = ("cdliId",)
CDLI_WORD_FEATURES_IN_PARTS = (
    "bearer", "frame", "labels", "lang", "lemma", "misc", "morph",
    "person", "pos", "role", "sentStart")
MISC_KEY_OF_A_FEATURE = {"lang": "Lang", "person": "Person",
                         "role": "Role", "frame": "Frame"}
MISC_KEY_OF_THE_SENTENCE_START = "SentB"
BEARER_OF_A_NAME_NOT_LOOKED_AT = "1"

HEADER_LINES_OF_THE_WORD_IN_PARTS = (
    FORMAT_LINE,
    f"#T_SP={POS_TYPE}|PosValue|coarseValue",
    f"#T_SP={LEMMA_TYPE}|value",
    f"#T_SP={CDLI_COMPUTED_TYPE}|" + "|".join(CDLI_COMPUTED_FEATURES),
    f"#T_SP={CDLI_WORD_TYPE}|" + "|".join(CDLI_WORD_FEATURES_IN_PARTS),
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


def to_tsv(doc: Document,
           layer_schema: int = SCHEMA_OF_THE_WHOLE_WORD) -> str:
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

    word_in_parts = layer_schema == SCHEMA_OF_THE_WORD_IN_PARTS
    lines = list(HEADER_LINES_OF_THE_WORD_IN_PARTS if word_in_parts
                 else HEADER_LINES) + ["", ""]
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
                              begin, end, position, in_dependency,
                              word_in_parts))
        offset -= 1  # no space after the last token of a sentence
    return "\n".join(lines) + "\n"


def _optional(value: str) -> str:
    """A nullable feature cell: null when the column is unannotated."""
    return escape_value(value) if value not in ("_", "") else "*"


def lemma_as_picked(parts: WordParts) -> str:
    """The value of the ``lemma`` feature: entry and sense as one
    pair, ``dab[seize//take_charge_of]``; for a name its key."""
    if not parts.citation_form:
        return ""
    if parts.bearer:
        return parts.citation_form + (
            SENSE_SEPARATOR + parts.sense if parts.sense else "")
    sense = SENSE_SEPARATOR + parts.sense if parts.sense else ""
    return f"{parts.citation_form}[{parts.guide_word}{sense}]"


def _cells_of_the_word_in_parts(token: Token) -> list[str]:
    misc_of_the_features: dict[str, str] = {}
    other_misc_items: list[str] = []
    starts_a_sentence = False
    for item in ([] if token.misc in ("_", "") else token.misc.split("|")):
        key, separator, value = item.partition("=")
        feature = next((name for name, misc_key
                        in MISC_KEY_OF_A_FEATURE.items()
                        if misc_key == key and separator), None)
        if key == MISC_KEY_OF_THE_SENTENCE_START and value == "Y":
            starts_a_sentence = True
        elif feature is not None:
            misc_of_the_features[feature] = value
        elif item:
            other_misc_items.append(item)

    parts = split_word(token.segm, token.xpos)
    parts_of_segm_alone = split_word(token.segm, "_") \
        if parts is None else None
    if parts is None and parts_of_segm_alone is not None \
            and not parts_of_segm_alone.is_empty:
        # SEGM splits though its slots and the labels differ in number:
        # the lemma can be picked, the labels stay one string
        values = {
            "lemma": lemma_as_picked(parts_of_segm_alone),
            "bearer": parts_of_segm_alone.bearer,
            "morph": parts_of_segm_alone.morphology
            or PLACE_OF_THE_LEXICAL_UNIT,
            "labels": token.xpos,
        }
    elif parts is None:
        values = {"morph": token.segm, "labels": token.xpos}
    elif parts.is_empty:
        values = {}
    else:
        values = {
            "lemma": lemma_as_picked(parts),
            "bearer": parts.bearer,
            "morph": parts.morphology or PLACE_OF_THE_LEXICAL_UNIT,
            "pos": parts.part_of_speech,
            "labels": (parts.labels or PLACE_OF_THE_LEXICAL_UNIT)
            if parts.part_of_speech else "",
        }
    values.update(misc_of_the_features)
    values["misc"] = "|".join(other_misc_items)
    cells = []
    for feature in CDLI_WORD_FEATURES_IN_PARTS:
        if feature == "sentStart":
            cells.append("true" if starts_a_sentence else "false")
        else:
            # a part may itself be an underscore (the name "_[1]" of a
            # broken text), so only the empty string is a null cell
            value = values.get(feature, "")
            cells.append(escape_value(value) if value else "*")
    return cells


def _row(token: Token, tsv_id: str, begin: int, end: int,
         position: dict[str, str], in_dependency: set[str],
         word_in_parts: bool = False) -> str:
    if token.xpos != "_" or token.cdli_id in in_dependency:
        pos_cells = [_optional(token.xpos),
                     _optional(upos_of(token.xpos))]
    else:
        pos_cells = ["_", "_"]

    lemma = lemma_of(token.segm)
    lemma_cells = [escape_value(lemma)] if lemma != "_" else ["_"]

    if word_in_parts:
        word_cells = [escape_value(token.cdli_id)] \
            + _cells_of_the_word_in_parts(token)
    else:
        cf, gw, sense = derived_features(token.segm)
        word_cells = [
            escape_value(token.cdli_id),
            _optional(cf), _optional(gw), _optional(token.misc),
            _optional(token.segm), _optional(sense),
            _optional(token.xpos)]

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


def _parts_of_the_lemma_as_picked(lemma: str) -> tuple[str, str, str]:
    """(citation form, guide word, sense) of a ``lemma`` value; the
    guide word is empty for the key of a name."""
    if lemma.endswith("]") and "[" in lemma:
        citation_form, _, gloss = lemma[:-1].partition("[")
        guide_word, _, sense = gloss.partition(SENSE_SEPARATOR)
        return citation_form, guide_word, sense
    citation_form, _, sense = lemma.partition(SENSE_SEPARATOR)
    return citation_form, "", sense


def _columns_from_the_word_in_parts(
        features: dict[str, str | None]
        ) -> tuple[str, str, str, str] | str:
    """(SEGM, XPOSTAG, MISC, note for the provenance) of a word read in
    parts, or the reason why the parts do not make an analysis."""
    def value_of(name: str) -> str:
        return features.get(name) or ""

    lemma, bearer = value_of("lemma"), value_of("bearer")
    morph, pos, labels = value_of("morph"), value_of("pos"), \
        value_of("labels")
    place = PLACE_OF_THE_LEXICAL_UNIT
    note = ""

    if not lemma and not bearer:
        if place in morph:
            return ("morphology is written but no lemma is picked "
                    f"({morph!r})")
        segm = morph or "_"
    else:
        citation_form, guide_word, sense = \
            _parts_of_the_lemma_as_picked(lemma)
        if not citation_form:
            return f"a bearer ({bearer}) without the name it belongs to"
        if not guide_word and not bearer:
            bearer = BEARER_OF_A_NAME_NOT_LOOKED_AT
            note = (f"the name {citation_form} had no bearer; "
                    f"[{bearer}] is written")
        if guide_word and bearer:
            return (f"{lemma} is a word of the dictionary, and a "
                    f"bearer ({bearer}) belongs to a name")
        assembled = assemble_word(WordParts(
            citation_form=citation_form, guide_word=guide_word,
            bearer=bearer, sense=sense,
            morphology="" if morph == place else morph))
        if assembled is None:
            return (f"the morphology {morph!r} must hold {place} "
                    "once, where the lemma stands")
        segm = assembled[0]

    labels_hold_the_place = place in labels.split(".")
    if not pos:
        if labels_hold_the_place:
            return (f"labels are written ({labels!r}) but no part of "
                    "speech is picked")
        xpos = labels or "_"
    elif not labels or labels == place:
        xpos = pos
    elif labels.split(".").count(place) != 1:
        return (f"the labels {labels!r} must hold {place} once, "
                "where the part of speech stands")
    else:
        xpos = ".".join(pos if label == place else label
                        for label in labels.split("."))

    misc_items = [item for item in value_of("misc").split("|") if item]
    if value_of("sentStart") == "true":
        misc_items.append(f"{MISC_KEY_OF_THE_SENTENCE_START}=Y")
    for feature, misc_key in MISC_KEY_OF_A_FEATURE.items():
        if value_of(feature):
            misc_items.append(f"{misc_key}={value_of(feature)}")
    return segm, xpos, "|".join(misc_items) or "_", note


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


def _value_or_none(raw: str) -> str | None:
    """The value of a feature cell, None when the cell is null. A
    value that is itself an underscore stays apart from a null cell."""
    value, _ = _strip_disambiguation(raw)
    if value in ("_", "*"):
        return None
    return unescape_value(value)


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
    word_in_parts = word_layer.feature_column("lemma") is not None \
        and word_layer.feature_column("segm") is None
    canonical_features = ("lemma", "bearer", "morph", "pos", "labels") \
        if word_in_parts else ("cdliId", "segm", "xpos", "misc")
    word_columns = {name: word_layer.feature_column(name)
                    for name in canonical_features}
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

    if word_in_parts:
        word_columns.update({
            name: word_layer.feature_column(name)
            for name in ("lang", "sentStart", "person", "role", "frame",
                         "misc")})
        computed_layer = next(
            (l for l in layers if l.type_name == CDLI_COMPUTED_TYPE),
            None)
        word_columns["cdliId"] = None if computed_layer is None \
            else computed_layer.feature_column("cdliId")
    presence_column = word_columns["lemma"] if word_in_parts \
        else word_columns["cdliId"]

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

        raw_word = cells[presence_column]
        annotation_was_deleted = raw_word == "_"
        if word_in_parts and word_as_sent is None \
                and word_columns["cdliId"] is not None:
            word_as_sent = _value_or_none(_split_stacked(
                cells[word_columns["cdliId"]])[0])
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
            if word_in_parts:
                cdli_id = word_as_sent or ""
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
                    "cdliId" if not word_in_parts else
                    f"token {tsv_id} ({form!r}): no word ID, neither "
                    "from the words as sent nor on the layer "
                    f"{CDLI_COMPUTED_TYPE}"))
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

        if word_in_parts:
            columns_of_the_word = _columns_from_the_word_in_parts({
                name: None if index is None or annotation_was_deleted
                else _value_or_none(_split_stacked(cells[index])[0])
                for name, index in word_columns.items()
                if name != "cdliId"})
            if isinstance(columns_of_the_word, str):
                issues.append(Issue(
                    line_no, f"{cdli_id} {form}: {columns_of_the_word}"))
                continue
            segm, xpos, misc, note = columns_of_the_word
            if note:
                reader_notes.append(f"{cdli_id} {form}: {note}")
            token = Token(cdli_id=cdli_id, form=form, segm=segm,
                          xpos=xpos, misc=misc)
        else:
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
