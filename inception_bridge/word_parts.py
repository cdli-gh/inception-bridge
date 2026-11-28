"""The parts of one word's analysis, split from SEGM and XPOSTAG and
assembled back.

``lugal[king][-ak][-ø]`` with ``N.GEN.ABS`` splits into the lemma
``lugal[king]``, the morphology ``~[-ak][-ø]``, the part of speech ``N``
and the labels ``~.GEN.ABS``. ``~`` stands for the lexical unit, as in
the MORPH column of ORACC. A name carries its bearer in the bracket:
``Abbasaga[1]-ta`` with ``PN.ABL`` gives the lemma ``Abbasaga``, the
bearer ``1``, the morphology ``~-ta`` and the labels ``~.ABL``.

A word that does not split (a SEGM that does not parse, slots and
labels of different counts) is carried whole by the callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .segm import SegmError, lexical_unit, split_units

PLACE_OF_THE_LEXICAL_UNIT = "~"
EMPTY_COLUMN = "_"
SENSE_SEPARATOR = "//"
BEARER_IN_THE_BRACKET = re.compile(r"R\d+|\d+")


@dataclass(frozen=True)
class WordParts:
    citation_form: str = ""
    guide_word: str = ""
    bearer: str = ""
    sense: str = ""
    morphology: str = ""
    part_of_speech: str = ""
    labels: str = ""

    @property
    def lemma(self) -> str:
        if not self.citation_form:
            return ""
        if self.bearer:
            return self.citation_form
        return f"{self.citation_form}[{self.guide_word}]"

    @property
    def is_empty(self) -> bool:
        return self == WordParts()


def _span_of_the_lexical_unit(segm: str) -> tuple[int, int] | None:
    units = split_units(segm)
    unit = lexical_unit(units)
    if unit is None or unit.gloss is None:
        return None
    lexical_text = f"{unit.base}[{unit.gloss}]"
    depth = 0
    start_of_the_chunk = 0
    for position, character in enumerate(segm + "-"):
        if character == "[":
            depth += 1
        elif character == "]":
            depth -= 1
        elif character == "-" and depth == 0:
            if segm.startswith(lexical_text, start_of_the_chunk):
                return (start_of_the_chunk,
                        start_of_the_chunk + len(lexical_text))
            start_of_the_chunk = position + 1
    return None


def split_word(segm: str, xpostag: str) -> WordParts | None:
    """The parts of a word, or None when the word has to stay whole."""
    segm_is_empty = segm in (EMPTY_COLUMN, "")
    xpostag_is_empty = xpostag in (EMPTY_COLUMN, "")
    if segm_is_empty and xpostag_is_empty:
        return WordParts()
    if segm_is_empty or PLACE_OF_THE_LEXICAL_UNIT in segm \
            or PLACE_OF_THE_LEXICAL_UNIT in xpostag:
        return None

    try:
        units = split_units(segm)
        span = _span_of_the_lexical_unit(segm)
    except SegmError:
        return None
    unit = lexical_unit(units)
    if span is None or unit is None or unit.gloss is None:
        return None

    main_gloss, separator, sense = unit.gloss.partition(SENSE_SEPARATOR)
    gloss_is_a_bearer = BEARER_IN_THE_BRACKET.fullmatch(main_gloss) \
        is not None
    morphology = (segm[:span[0]] + PLACE_OF_THE_LEXICAL_UNIT
                  + segm[span[1]:])

    part_of_speech = ""
    labels = ""
    if not xpostag_is_empty:
        labels_of_the_slots = xpostag.split(".")
        if len(labels_of_the_slots) != len(units):
            return None
        slot_of_the_lexical_unit = units.index(unit)
        part_of_speech = labels_of_the_slots[slot_of_the_lexical_unit]
        labels_of_the_slots[slot_of_the_lexical_unit] = \
            PLACE_OF_THE_LEXICAL_UNIT
        labels = ".".join(labels_of_the_slots)

    return WordParts(
        citation_form=unit.base,
        guide_word="" if gloss_is_a_bearer else main_gloss,
        bearer=main_gloss if gloss_is_a_bearer else "",
        sense=sense if separator else "",
        morphology="" if morphology == PLACE_OF_THE_LEXICAL_UNIT
        else morphology,
        part_of_speech=part_of_speech,
        labels="" if labels == PLACE_OF_THE_LEXICAL_UNIT else labels)


def assemble_word(parts: WordParts) -> tuple[str, str] | None:
    """(SEGM, XPOSTAG) of the parts, or None when they do not fit
    together (a morphology without a lemma, a lemma with neither guide
    word nor bearer, labels without a part of speech).
    """
    if parts.is_empty:
        return EMPTY_COLUMN, EMPTY_COLUMN

    if not parts.citation_form:
        return None
    if bool(parts.guide_word) == bool(parts.bearer):
        return None
    gloss = parts.bearer or parts.guide_word
    if parts.sense:
        gloss += SENSE_SEPARATOR + parts.sense
    lexical_text = f"{parts.citation_form}[{gloss}]"

    morphology = parts.morphology or PLACE_OF_THE_LEXICAL_UNIT
    if morphology.count(PLACE_OF_THE_LEXICAL_UNIT) != 1:
        return None
    segm = morphology.replace(PLACE_OF_THE_LEXICAL_UNIT, lexical_text)

    if not parts.part_of_speech:
        if parts.labels:
            return None
        return segm, EMPTY_COLUMN
    labels = parts.labels or PLACE_OF_THE_LEXICAL_UNIT
    if labels.split(".").count(PLACE_OF_THE_LEXICAL_UNIT) != 1:
        return None
    xpostag = ".".join(
        parts.part_of_speech if label == PLACE_OF_THE_LEXICAL_UNIT
        else label
        for label in labels.split("."))
    return segm, xpostag
