"""SEGM morpheme analysis: unit segmentation and derived features.

SEGM and XPOSTAG are position-aligned sequences over one morpheme
analysis (docs/CONVENTIONS.md). SEGM is primary: XPOS cannot regenerate
it, and SEGM is not a segmentation of the surface text (bracketed
morphemes are unwritten, the lexical segment is normalised), so it is
carried as one editable string and only *analysed* here:

* ``split_units`` cuts a SEGM string into its morpheme slots, e.g.
  ``i-ni[-b]-la[weigh]-e-a`` into ``i / ni / [-b] / la[weigh] / e / a``
  (six slots, matching ``FIN.L1.3-SG-NH-P.V.3-SG-A.SUB``);
* ``derived_features`` extracts the locked display features cf, gw and
  sense from the lexical unit (``la[weigh]`` gives cf ``la``, gw
  ``weigh``; a ``gw//sense`` gloss splits into both);
* ``validate_slots`` is the export-time consistency check: the number
  of SEGM units must equal the number of dot-separated XPOSTAG labels.
  A mismatch or an unparseable SEGM parks the document.

A SEGM string that does not parse is never a reason to drop data on
import: callers carry the raw string and skip the derived features.
"""

from __future__ import annotations

from dataclasses import dataclass

from .cdli_conll import Document, Issue


@dataclass(frozen=True)
class SegmUnit:
    base: str          # text outside brackets, "" for [-ak] style units
    gloss: str | None  # bracket content, None when the unit has none


class SegmError(ValueError):
    pass


def _split_chunk(chunk: str, segm: str) -> list[SegmUnit]:
    base = ""
    groups: list[str] = []
    rest = chunk
    while rest:
        open_at = rest.find("[")
        if open_at == -1:
            if groups:
                raise SegmError(
                    f"text after a bracket group in {segm!r}")
            base = rest
            break
        close_at = rest.find("]", open_at)
        if close_at == -1:
            raise SegmError(f"unbalanced brackets in {segm!r}")
        before = rest[:open_at]
        if before:
            if groups:
                raise SegmError(
                    f"text after a bracket group in {segm!r}")
            base = before
        if "[" in rest[open_at + 1:close_at]:
            raise SegmError(f"nested brackets in {segm!r}")
        groups.append(rest[open_at + 1:close_at])
        rest = rest[close_at + 1:]

    units: list[SegmUnit] = []
    if base and groups and not groups[0].startswith("-"):
        units.append(SegmUnit(base, groups[0]))
        groups = groups[1:]
    elif base:
        units.append(SegmUnit(base, None))
    for gloss in groups:
        units.append(SegmUnit("", gloss))
    return units


def split_units(segm: str) -> list[SegmUnit]:
    """The morpheme slots of a SEGM string, or raise SegmError.

    Top-level hyphens separate slots; a bracket group belongs to the
    preceding base only when it is a lexical gloss (does not start with
    ``-``); further bracket groups are slots of their own.
    """
    if segm == "_" or not segm:
        raise SegmError(f"empty SEGM {segm!r}")

    chunks: list[str] = []
    depth = 0
    current = ""
    for ch in segm:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                raise SegmError(f"unbalanced brackets in {segm!r}")
        if ch == "-" and depth == 0:
            chunks.append(current)
            current = ""
        else:
            current += ch
    if depth != 0:
        raise SegmError(f"unbalanced brackets in {segm!r}")
    chunks.append(current)

    units: list[SegmUnit] = []
    for chunk in chunks:
        if not chunk:
            raise SegmError(f"empty morpheme slot in {segm!r}")
        units.extend(_split_chunk(chunk, segm))
    if not units:
        raise SegmError(f"no morpheme slots in {segm!r}")
    return units


def lexical_unit(units: list[SegmUnit]) -> SegmUnit | None:
    """The citation-form unit: first base with a non-morpheme gloss."""
    for unit in units:
        if unit.base and unit.gloss is not None \
                and not unit.gloss.startswith("-"):
            return unit
    return None


def derived_features(segm: str) -> tuple[str, str, str]:
    """(cf, gw, sense) from a SEGM string, empty strings when not
    derivable. Never raises: an unparseable SEGM just derives nothing.
    """
    if segm == "_":
        return "", "", ""
    try:
        unit = lexical_unit(split_units(segm))
    except SegmError:
        return "", "", ""
    if unit is None or unit.gloss is None:
        return "", "", ""
    gw, separator, sense = unit.gloss.partition("//")
    return unit.base, gw, sense if separator else ""


LABEL_WITHOUT_A_SEGMENT = "NF"


def xpos_labels(xpos: str) -> list[str]:
    return xpos.split(".")


def validate_slots(doc: Document,
                   baseline: dict[str, tuple[str, str]] | None = None
                   ) -> list[Issue]:
    """Export-time slot-count check over a whole document.

    For every checked token, the SEGM unit count must equal the
    XPOSTAG label count; an unparseable SEGM is an issue too. An empty
    list means the document may be submitted.

    ``baseline`` maps cdli_id -> (segm, xpos) of the current CDLI
    source; tokens whose annotation matches it are skipped, so the
    check gates what the round trip changed without parking documents
    over pre-existing corpus mismatches. NF has no segment and is
    left out of the count, as in the CDLI-CoNLL checker. Pass None to
    check every token.
    """
    issues: list[Issue] = []
    for token in doc.tokens:
        if token.segm == "_" or token.xpos == "_":
            continue
        if baseline is not None and \
                baseline.get(token.cdli_id) == (token.segm, token.xpos):
            continue
        try:
            units = split_units(token.segm)
        except SegmError as err:
            issues.append(Issue(
                0, f"{token.cdli_id}: SEGM does not parse: {err}"))
            continue
        labels = [label for label in xpos_labels(token.xpos)
                  if label != LABEL_WITHOUT_A_SEGMENT]
        if len(units) != len(labels):
            issues.append(Issue(
                0, f"{token.cdli_id}: SEGM {token.segm!r} has "
                f"{len(units)} morpheme slot(s) but XPOSTAG "
                f"{token.xpos!r} has {len(labels)} label(s)"))
    return issues
