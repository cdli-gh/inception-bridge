"""Parsing and serialisation of CDLI-CoNLL files.

CDLI-CoNLL is the canonical annotation format at both boundaries of the
INCEpTION round trip. A file holds one text:

    #new_text=P100065
    # ID  FORM  SEGM  XPOSTAG  HEAD  DEPREL  MISC
    o.1.1  1(u)  1(u)[ten]  NU  _  _  _
    ...

Parsing applies the normalisations declared in docs/CONVENTIONS.md
(trailing whitespace stripped, short rows padded with underscores) and
fails loudly on anything it cannot represent losslessly: the round trip
guarantee is serialize(parse(x)) == serialize(parse(serialize(parse(x))))
and any input that would silently degrade is rejected with a report.
"""

from __future__ import annotations

from dataclasses import dataclass, field

CDLI_FIELDS = ("ID", "FORM", "SEGM", "XPOSTAG", "HEAD", "DEPREL", "MISC")
COLUMN_HEADER = "# " + "\t".join(CDLI_FIELDS)
NEW_TEXT_PREFIX = "#new_text="


class ConversionError(Exception):
    """Raised when input cannot be converted without losing data.

    ``issues`` lists every problem found, so a single failed conversion
    yields a complete report instead of stopping at the first error.
    """

    def __init__(self, source: str, issues: list["Issue"]):
        self.source = source
        self.issues = issues
        lines = [f"{source}: {len(issues)} issue(s)"]
        lines += [f"  line {i.line_no}: {i.message}" for i in issues]
        super().__init__("\n".join(lines))


@dataclass(frozen=True)
class Issue:
    line_no: int
    message: str


@dataclass
class Token:
    """One word, with the hierarchical CDLI word ID (e.g. ``o.1.1``)."""

    cdli_id: str
    form: str
    segm: str = "_"
    xpos: str = "_"
    head: str = "_"  # "_", "0" (root) or the cdli_id of the head
    deprel: str = "_"
    misc: str = "_"

    def row(self) -> str:
        return "\t".join(
            (self.cdli_id, self.form, self.segm, self.xpos,
             self.head, self.deprel, self.misc))


@dataclass
class Document:
    text_id: str
    tokens: list[Token] = field(default_factory=list)
    # Comment lines other than #new_text= and the column header,
    # preserved verbatim (they are regenerated, these are not).
    extra_comments: list[str] = field(default_factory=list)
    # Word IDs whose annotation was deleted in INCEpTION and whose
    # identity the reader took from the words as they were sent.
    words_without_annotation: list[str] = field(default_factory=list)
    # What the reader of an export put right by itself, for the
    # provenance of the submission.
    reader_notes: list[str] = field(default_factory=list)


def _is_column_header(line: str) -> bool:
    parts = [p.strip() for p in line.lstrip("#").strip().split("\t")]
    if len(parts) == 1:  # tolerate space-separated header variants
        parts = line.lstrip("#").strip().split()
    return parts == list(CDLI_FIELDS)


def parse(text: str, source: str = "<string>") -> Document:
    """Parse CDLI-CoNLL content into a Document, or raise ConversionError."""
    issues: list[Issue] = []
    text_id: str | None = None
    extra_comments: list[str] = []
    tokens: list[Token] = []

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith(NEW_TEXT_PREFIX):
                value = line[len(NEW_TEXT_PREFIX):].strip()
                if text_id is None:
                    text_id = value
                else:
                    issues.append(Issue(
                        line_no,
                        f"second {NEW_TEXT_PREFIX} header ({value!r}); "
                        "one text per file"))
            elif _is_column_header(line):
                pass  # regenerated on output
            else:
                extra_comments.append(line)
            continue

        fields = line.split("\t")
        while fields and fields[-1] == "":
            fields.pop()
        while len(fields) > len(CDLI_FIELDS) and fields[-1] == "_":
            fields.pop()
        if len(fields) > len(CDLI_FIELDS):
            issues.append(Issue(
                line_no,
                f"{len(fields)} columns, expected at most "
                f"{len(CDLI_FIELDS)}: {line!r}"))
            continue
        if len(fields) < 2:
            issues.append(Issue(line_no, f"missing FORM column: {line!r}"))
            continue
        fields = [f if f != "" else "_" for f in fields]
        fields += ["_"] * (len(CDLI_FIELDS) - len(fields))
        cdli_id, form, segm, xpos, head, deprel, misc = fields
        if " " in cdli_id:
            issues.append(Issue(line_no, f"malformed word ID {cdli_id!r}"))
            continue
        tokens.append(Token(cdli_id, form, segm, xpos, head, deprel, misc))

    if text_id is None:
        issues.append(Issue(0, f"missing {NEW_TEXT_PREFIX} header"))
        text_id = ""

    seen: dict[str, int] = {}
    for tok in tokens:
        if tok.cdli_id in seen:
            issues.append(Issue(0, f"duplicate word ID {tok.cdli_id!r}"))
        seen[tok.cdli_id] = 1
    for tok in tokens:
        if tok.head not in ("_", "0") and tok.head not in seen:
            issues.append(Issue(
                0, f"{tok.cdli_id}: HEAD {tok.head!r} is not a word ID "
                "in this text"))

    if issues:
        raise ConversionError(source, issues)
    return Document(text_id=text_id, tokens=tokens,
                    extra_comments=extra_comments)


def serialize(doc: Document) -> str:
    """Canonical CDLI-CoNLL serialisation of a Document."""
    lines = [NEW_TEXT_PREFIX + doc.text_id, COLUMN_HEADER]
    lines += doc.extra_comments
    lines += [tok.row() for tok in doc.tokens]
    return "\n".join(lines) + "\n"


# Sentence segmentation is annotation, not file structure: the MISC
# column of a sentence-initial word carries SentB=Y (one item among
# |-separated MISC attributes). The first word of a text starts a
# sentence implicitly; nothing is numbered, scripts count.
SENTENCE_MARKER = "SentB=Y"


def starts_sentence(token: Token) -> bool:
    return SENTENCE_MARKER in token.misc.split("|")


def sentence_groups(doc: Document) -> list[list[Token]]:
    """Tokens grouped into marked sentences; one group when unmarked."""
    groups: list[list[Token]] = []
    for token in doc.tokens:
        if not groups or starts_sentence(token):
            groups.append([])
        groups[-1].append(token)
    return groups


def sentence_issues(doc: Document) -> list[Issue]:
    """Dependency arcs crossing a marked sentence boundary.

    An arc into another sentence means either the arc or the SentB
    marker is wrong; report it rather than guessing.
    """
    groups = sentence_groups(doc)
    if len(groups) < 2:
        return []
    group_of = {token.cdli_id: index
                for index, group in enumerate(groups)
                for token in group}
    issues: list[Issue] = []
    for token in doc.tokens:
        if token.head in ("_", "0"):
            continue
        if group_of[token.head] != group_of[token.cdli_id]:
            issues.append(Issue(
                0, f"{token.cdli_id}: HEAD {token.head} lies in "
                "another marked sentence; either the arc or a "
                f"{SENTENCE_MARKER} marker is wrong"))
    return issues
