"""Field-by-field merge of an INCEpTION export with the text as it is
on CDLI at the moment of export.

Three versions of one text take part:

* the base, the CDLI text as fetched at import, before pre-annotation;
* the INCEpTION export;
* the site, the CDLI text at the moment of export.

For each word (word ID and form) and each field, a value changed on
one side only is kept, the same change on both sides is kept once, and
two different changes are a conflict: the result carries the INCEpTION
value and the conflict is listed for the reviewer.

The fields of a word are its lemma, bearer, sense, morphology, part of
speech and labels (word_parts), its head with its relation, and each
MISC key. A word whose analysis does not split in all three versions
is merged on SEGM and XPOSTAG as wholes.

Words follow the site: a word added there is taken as it is, a word
removed or read differently there loses what INCEpTION did to it, and
that loss is listed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .cdli_conll import Document, Token, sentence_issues
from .word_parts import WordParts, assemble_word, split_word

LEMMA = "lemma"
BEARER = "bearer"
SENSE = "sense"
MORPHOLOGY = "morphology"
PART_OF_SPEECH = "part_of_speech"
LABELS = "labels"
HEAD_AND_RELATION = "head_and_relation"
MISC = "misc"
WHOLE_SEGM = "segm"
WHOLE_XPOSTAG = "xpostag"

FIELDS_INSIDE_SEGM = (LEMMA, BEARER, SENSE, MORPHOLOGY)
FIELDS_INSIDE_XPOSTAG = (PART_OF_SPEECH, LABELS)
EMPTY_COLUMN = "_"
MISC_SEPARATOR = "|"


@dataclass(frozen=True)
class Conflict:
    cdli_id: str
    form: str
    field_name: str
    base_value: str
    inception_value: str
    site_value: str


@dataclass(frozen=True)
class LostWork:
    cdli_id: str
    form: str
    reason: str
    inception_row: str


@dataclass(frozen=True)
class RemovedValue:
    cdli_id: str
    form: str
    field_name: str
    base_value: str


@dataclass
class MergeOutcome:
    document: Document | None = None
    words_not_as_sent: list[str] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    lost_work: list[LostWork] = field(default_factory=list)
    values_removed_in_inception: list[RemovedValue] = field(
        default_factory=list)
    changes_left_out_of_the_pass: list[str] = field(default_factory=list)
    words_added_on_the_site: list[str] = field(default_factory=list)
    words_removed_on_the_site: list[str] = field(default_factory=list)
    words_read_differently_on_the_site: list[str] = field(
        default_factory=list)
    fields_taken_from_inception: int = 0
    fields_taken_from_the_site: int = 0

    @property
    def words_changed_on_the_site(self) -> int:
        return (len(self.words_added_on_the_site)
                + len(self.words_removed_on_the_site)
                + len(self.words_read_differently_on_the_site))

    def summary(self) -> dict:
        return {
            "fields_taken_from_inception": self.fields_taken_from_inception,
            "fields_taken_from_the_site": self.fields_taken_from_the_site,
            "conflicts": [
                {"word": conflict.cdli_id, "form": conflict.form,
                 "field": conflict.field_name,
                 "at_import": conflict.base_value,
                 "inception": conflict.inception_value,
                 "site": conflict.site_value}
                for conflict in self.conflicts],
            "lost_work": [
                {"word": lost.cdli_id, "form": lost.form,
                 "reason": lost.reason,
                 "inception_row": lost.inception_row}
                for lost in self.lost_work],
            "values_removed_in_inception": [
                {"word": removed.cdli_id, "form": removed.form,
                 "field": removed.field_name,
                 "at_import": removed.base_value}
                for removed in self.values_removed_in_inception],
            "changes_left_out_of_the_pass":
                self.changes_left_out_of_the_pass,
            "words_added_on_the_site": self.words_added_on_the_site,
            "words_removed_on_the_site": self.words_removed_on_the_site,
            "words_read_differently_on_the_site":
                self.words_read_differently_on_the_site,
        }


def misc_items(misc: str) -> dict[str, str | None]:
    """The MISC column as ordered ``Key -> Value``; an item without
    ``=`` is a key with the value None."""
    items: dict[str, str | None] = {}
    if misc in (EMPTY_COLUMN, ""):
        return items
    for item in misc.split(MISC_SEPARATOR):
        if not item:
            continue
        key, separator, value = item.partition("=")
        items[key] = value if separator else None
    return items


def misc_column(items: dict[str, str | None]) -> str:
    if not items:
        return EMPTY_COLUMN
    return MISC_SEPARATOR.join(
        key if value is None else f"{key}={value}"
        for key, value in items.items())


class _NoSuchKey:
    def __str__(self) -> str:
        return ""


NO_SUCH_KEY = _NoSuchKey()


def _is_read_back(field_name: str,
                  fields_read_back: frozenset[str] | None) -> bool:
    if fields_read_back is None or field_name in fields_read_back:
        return True
    return field_name.startswith(MISC + ":") and MISC in fields_read_back


def _shown(value) -> str:
    if value is None:
        return ""
    if isinstance(value, tuple):
        return " ".join(str(part) for part in value)
    return str(value)


class _WordMerge:
    def __init__(self, base: Token, inception: Token, site: Token,
                 fields_read_back: frozenset[str] | None,
                 annotation_was_deleted: bool,
                 relations_read_back: frozenset[str] | None = None):
        self.base = base
        self.inception = inception
        self.site = site
        self.fields_read_back = fields_read_back
        self.relations_read_back = relations_read_back
        self.annotation_was_deleted = annotation_was_deleted
        self.outcome = MergeOutcome()

    def word(self) -> str:
        return f"{self.base.cdli_id} {self.base.form}"

    def merged_value(self, field_name: str, base_value, inception_value,
                     site_value, absent="", read_back: bool | None = None):
        if read_back is None:
            read_back = _is_read_back(field_name, self.fields_read_back)
        if not read_back:
            if inception_value != base_value \
                    and not self.annotation_was_deleted:
                self.outcome.changes_left_out_of_the_pass.append(
                    f"{self.word()}: {field_name} changed in INCEpTION "
                    "outside the fields of the pass; the change is "
                    "not taken")
            inception_value = base_value
        if inception_value == base_value:
            if site_value != base_value:
                self.outcome.fields_taken_from_the_site += 1
            return site_value
        self.outcome.fields_taken_from_inception += 1
        if base_value != absent and inception_value == absent:
            self.outcome.values_removed_in_inception.append(RemovedValue(
                self.base.cdli_id, self.base.form, field_name,
                _shown(base_value)))
        if site_value not in (base_value, inception_value):
            self.outcome.conflicts.append(Conflict(
                self.base.cdli_id, self.base.form, field_name,
                _shown(base_value), _shown(inception_value),
                _shown(site_value)))
        return inception_value

    def analysis_by_parts(self) -> tuple[str, str] | None:
        """(SEGM, XPOSTAG) merged part by part, or None when the word
        splits in no way in all three versions.

        A word whose SEGM splits while its slots and labels differ in
        number is merged by parts on SEGM, and whole on XPOSTAG.
        """
        versions = (self.base, self.inception, self.site)
        parts_of_the_versions = [
            split_word(token.segm, token.xpos) for token in versions]
        xpostag_in_parts = all(
            parts is not None for parts in parts_of_the_versions)
        if not xpostag_in_parts:
            parts_of_the_versions = [
                split_word(token.segm, EMPTY_COLUMN)
                for token in versions]
            if any(parts is None for parts in parts_of_the_versions):
                return None
        base, inception, site = parts_of_the_versions

        def lemma_of(parts: WordParts) -> tuple[str, str]:
            return parts.citation_form, parts.guide_word

        outcome_before_the_parts = self.outcome
        self.outcome = MergeOutcome()
        citation_form, guide_word = self.merged_value(
            LEMMA, lemma_of(base), lemma_of(inception), lemma_of(site),
            absent=("", ""))
        merged = WordParts(
            citation_form=citation_form,
            guide_word=guide_word,
            bearer=self.merged_value(
                BEARER, base.bearer, inception.bearer, site.bearer),
            sense=self.merged_value(
                SENSE, base.sense, inception.sense, site.sense),
            morphology=self.merged_value(
                MORPHOLOGY, base.morphology, inception.morphology,
                site.morphology),
            part_of_speech=self.merged_value(
                PART_OF_SPEECH, base.part_of_speech,
                inception.part_of_speech, site.part_of_speech)
            if xpostag_in_parts else "",
            labels=self.merged_value(
                LABELS, base.labels, inception.labels, site.labels)
            if xpostag_in_parts else "")
        assembled = assemble_word(merged)
        if assembled is not None and not xpostag_in_parts:
            assembled = (assembled[0], self.whole_column(
                WHOLE_XPOSTAG, FIELDS_INSIDE_XPOSTAG, self.base.xpos,
                self.inception.xpos, self.site.xpos))
        outcome_of_the_parts = self.outcome
        self.outcome = outcome_before_the_parts
        if assembled is not None:
            _add_counts_and_lists(self.outcome, outcome_of_the_parts)
        return assembled

    def whole_column(self, field_name: str, fields_inside: tuple[str, ...],
                     base_value: str, inception_value: str,
                     site_value: str) -> str:
        every_part_is_read_back = all(
            _is_read_back(part, self.fields_read_back)
            for part in fields_inside)
        return self.merged_value(
            field_name, base_value, inception_value, site_value,
            absent=EMPTY_COLUMN, read_back=every_part_is_read_back)

    def merged_misc(self) -> str:
        base = misc_items(self.base.misc)
        inception = misc_items(self.inception.misc)
        site = misc_items(self.site.misc)
        merged: dict[str, str | None] = {}
        keys_in_order = list(site)
        keys_in_order += [key for key in inception
                          if key not in keys_in_order]
        keys_in_order += [key for key in base if key not in keys_in_order]
        for key in keys_in_order:
            value = self.merged_value(
                f"{MISC}:{key}", base.get(key, NO_SUCH_KEY),
                inception.get(key, NO_SUCH_KEY),
                site.get(key, NO_SUCH_KEY), absent=NO_SUCH_KEY)
            if value is not NO_SUCH_KEY:
                merged[key] = value
        return misc_column(merged)

    def merged_token(self) -> Token:
        analysis = self.analysis_by_parts()
        if analysis is None:
            if self.annotation_was_deleted \
                    and self.fields_read_back is not None:
                self.outcome.changes_left_out_of_the_pass.append(
                    f"{self.word()}: the annotation was deleted in "
                    "INCEpTION, but what the pass covers cannot go "
                    "while the rest of the analysis stays; the word "
                    "keeps its analysis")
            analysis = (
                self.whole_column(
                    WHOLE_SEGM, FIELDS_INSIDE_SEGM, self.base.segm,
                    self.inception.segm, self.site.segm),
                self.whole_column(
                    WHOLE_XPOSTAG, FIELDS_INSIDE_XPOSTAG, self.base.xpos,
                    self.inception.xpos, self.site.xpos))
        arc_is_read_back = None
        if self.relations_read_back is not None \
                and _is_read_back(HEAD_AND_RELATION, self.fields_read_back):
            arc_is_read_back = bool(self.relations_read_back.intersection(
                (self.base.deprel, self.inception.deprel)))
        head, relation = self.merged_value(
            HEAD_AND_RELATION,
            (self.base.head, self.base.deprel),
            (self.inception.head, self.inception.deprel),
            (self.site.head, self.site.deprel),
            absent=(EMPTY_COLUMN, EMPTY_COLUMN),
            read_back=arc_is_read_back)
        return Token(
            cdli_id=self.site.cdli_id, form=self.site.form,
            segm=analysis[0], xpos=analysis[1], head=head,
            deprel=relation, misc=self.merged_misc())


def _add_counts_and_lists(outcome: MergeOutcome,
                          outcome_of_one_word: MergeOutcome) -> None:
    outcome.fields_taken_from_inception += \
        outcome_of_one_word.fields_taken_from_inception
    outcome.fields_taken_from_the_site += \
        outcome_of_one_word.fields_taken_from_the_site
    outcome.conflicts += outcome_of_one_word.conflicts
    outcome.values_removed_in_inception += \
        outcome_of_one_word.values_removed_in_inception
    outcome.changes_left_out_of_the_pass += \
        outcome_of_one_word.changes_left_out_of_the_pass


def merge(base: Document, inception: Document, site: Document,
          fields_read_back: frozenset[str] | None = None,
          relations_read_back: frozenset[str] | None = None
          ) -> MergeOutcome:
    """Merge the INCEpTION export into the site's text.

    ``fields_read_back`` names the fields of the pass; None reads every
    field back. A MISC key is named ``misc:Key``; ``misc`` alone names
    every key. ``relations_read_back`` narrows the arcs read back to
    those carrying one of the relations, before or after the work in
    INCEpTION.

    When the export does not hold the words that were sent,
    ``words_not_as_sent`` says so and no document is made.
    """
    outcome = MergeOutcome()

    words_sent = [(token.cdli_id, token.form) for token in base.tokens]
    words_back = [(token.cdli_id, token.form)
                  for token in inception.tokens]
    if words_sent != words_back:
        for position in range(max(len(words_sent), len(words_back))):
            sent = words_sent[position] \
                if position < len(words_sent) else None
            back = words_back[position] \
                if position < len(words_back) else None
            if sent != back:
                outcome.words_not_as_sent.append(
                    f"position {position + 1}: sent {sent}, "
                    f"came back {back}")
            if len(outcome.words_not_as_sent) >= 10:
                outcome.words_not_as_sent.append("...")
                break
        return outcome

    base_by_id = {token.cdli_id: token for token in base.tokens}
    inception_by_id = {token.cdli_id: token for token in inception.tokens}
    site_ids = {token.cdli_id for token in site.tokens}

    merged_tokens: list[Token] = []
    for site_token in site.tokens:
        base_token = base_by_id.get(site_token.cdli_id)
        if base_token is None:
            outcome.words_added_on_the_site.append(site_token.cdli_id)
            merged_tokens.append(Token(**vars(site_token)))
            continue
        inception_token = inception_by_id[site_token.cdli_id]
        if site_token.form != base_token.form:
            outcome.words_read_differently_on_the_site.append(
                site_token.cdli_id)
            if inception_token != base_token:
                outcome.lost_work.append(LostWork(
                    base_token.cdli_id, base_token.form,
                    f"read as {site_token.form} on the site since "
                    "the import", inception_token.row()))
            merged_tokens.append(Token(**vars(site_token)))
            continue
        merge_of_the_word = _WordMerge(
            base_token, inception_token, site_token, fields_read_back,
            annotation_was_deleted=site_token.cdli_id
            in inception.words_without_annotation,
            relations_read_back=relations_read_back)
        merged_tokens.append(merge_of_the_word.merged_token())
        _add_counts_and_lists(outcome, merge_of_the_word.outcome)

    for base_token in base.tokens:
        if base_token.cdli_id in site_ids:
            continue
        outcome.words_removed_on_the_site.append(base_token.cdli_id)
        inception_token = inception_by_id[base_token.cdli_id]
        if inception_token != base_token:
            outcome.lost_work.append(LostWork(
                base_token.cdli_id, base_token.form,
                "removed on the site since the import",
                inception_token.row()))

    outcome.document = Document(
        text_id=site.text_id, tokens=merged_tokens,
        extra_comments=list(site.extra_comments))
    return outcome


def problems_of_the_tree(document: Document) -> list[str]:
    """What makes the heads of a merged document unusable: a head that
    is no word of the text, a relation without a head, a cycle, an arc
    across marked sentences."""
    problems: list[str] = []
    head_of = {token.cdli_id: token.head for token in document.tokens}
    for token in document.tokens:
        if token.head == EMPTY_COLUMN:
            if token.deprel != EMPTY_COLUMN:
                problems.append(
                    f"{token.cdli_id}: relation {token.deprel!r} "
                    "without a head")
            continue
        if token.head != "0" and token.head not in head_of:
            problems.append(
                f"{token.cdli_id}: head {token.head!r} is no word of "
                "the merged text")

    words_in_a_reported_cycle: set[str] = set()
    for token in document.tokens:
        words_on_the_way: list[str] = []
        current = token.cdli_id
        while current not in ("0", EMPTY_COLUMN) \
                and current in head_of \
                and current not in words_on_the_way:
            words_on_the_way.append(current)
            current = head_of[current]
        if current not in words_on_the_way:
            continue
        cycle = words_on_the_way[words_on_the_way.index(current):]
        if not words_in_a_reported_cycle.intersection(cycle):
            problems.append("the heads form a cycle: "
                            + " -> ".join(cycle + [current]))
        words_in_a_reported_cycle.update(cycle)

    if not problems:
        problems += [issue.message for issue in sentence_issues(document)]
    return problems
