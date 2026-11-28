"""The passes of annotation.

A person works on one group of layers at a time. Each pass has its own
INCEpTION project per language, where the fields of the other passes
are hidden, and only the fields of the pass are read back from the
export: a hidden field is never taken as changed or removed.

``names_on_the_automated_line`` are the layers the pass checks; they
leave the ``#automated annotation`` line of the text at export.
"""

from __future__ import annotations

from dataclasses import dataclass

from .three_way_merge import (BEARER, HEAD_AND_RELATION, LABELS, LEMMA,
                              MISC, MORPHOLOGY, PART_OF_SPEECH, SENSE)


@dataclass(frozen=True)
class AnnotationPass:
    name: str
    fields_read_back: frozenset[str]
    names_on_the_automated_line: tuple[str, ...]
    # When set, only arcs carrying one of these relations are read back.
    relations_read_back: frozenset[str] | None = None


def _misc_key(key: str) -> str:
    return f"{MISC}:{key}"


WORDS = AnnotationPass(
    name="words",
    fields_read_back=frozenset({LEMMA, SENSE, BEARER, PART_OF_SPEECH,
                                _misc_key("Lang"), _misc_key("Person")}),
    names_on_the_automated_line=("lemma", "POS"))

QUANTITIES = AnnotationPass(
    name="quantities",
    fields_read_back=frozenset({HEAD_AND_RELATION, LEMMA, SENSE,
                                _misc_key("Sums")}),
    names_on_the_automated_line=("quantities",),
    relations_read_back=frozenset({"nummod", "total"}))

MORPHOLOGY_PASS = AnnotationPass(
    name="morphology",
    fields_read_back=frozenset({MORPHOLOGY, LABELS}),
    names_on_the_automated_line=("morph",))

SYNTAX = AnnotationPass(
    name="syntax",
    fields_read_back=frozenset({HEAD_AND_RELATION, _misc_key("SentB")}),
    names_on_the_automated_line=("syntax",))

ROLES = AnnotationPass(
    name="roles",
    fields_read_back=frozenset({LABELS, _misc_key("Role"),
                                _misc_key("Frame"), _misc_key("Date")}),
    names_on_the_automated_line=("roles",))

PASSES: dict[str, AnnotationPass] = {
    annotation_pass.name: annotation_pass
    for annotation_pass in (WORDS, QUANTITIES, MORPHOLOGY_PASS, SYNTAX,
                            ROLES)}

NAMES_OF_EVERY_LAYER_ON_THE_AUTOMATED_LINE: tuple[str, ...] = tuple(
    name for annotation_pass in (WORDS, MORPHOLOGY_PASS, QUANTITIES,
                                 SYNTAX, ROLES)
    for name in annotation_pass.names_on_the_automated_line)
