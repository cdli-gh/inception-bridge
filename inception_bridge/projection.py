"""Derived (non-canonical) CoNLL-U projections from CDLI-CoNLL fields.

XPOS carries the full templatic morphology string and is canonical.
LEMMA, UPOS and FEATS are convenience projections for annotators and
downstream tools; they are recomputed on import and discarded on export
(see docs/CONVENTIONS.md). The UPOS/FEATS tables come from mapping.json,
inherited from the CDLI-CoNLL-to-CoNLLU-Converter tool.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _mapping() -> dict:
    with resources.files(__package__).joinpath("mapping.json").open(
            encoding="utf-8") as fh:
        return json.load(fh)


def pos_tag_of(xpos: str) -> str:
    """The first POS tag found in the templatic string, the string itself if none."""
    table = _mapping()["xPOSTagMapping"]
    for part in xpos.split("."):
        if part in table:
            return part
    return xpos


def upos_of(xpos: str) -> str:
    """UPOS from the first POS tag found in the templatic string.

    Returns "_" for unannotated tokens and "X" when nothing maps.
    """
    if xpos == "_":
        return "_"
    return _mapping()["xPOSTagMapping"].get(pos_tag_of(xpos), "X")


# POS tags of named entities that imply Animacy=Hum.
_HUM_POS = {"PN", "DN", "RN"}


def feats_of(xpos: str) -> str:
    """UD-style FEATS projection of the templatic string, "_" if none.

    Feature names are normalised to UD spelling ("Verb Form" in the
    legacy mapping becomes "VerbForm") and emitted in sorted order.
    """
    if xpos == "_":
        return "_"
    m = _mapping()
    pos_table = m["xPOSTagMapping"]
    pos_tag = next((p for p in xpos.split(".") if p in pos_table), None)
    if pos_tag is None:
        return "_"
    upos = pos_table[pos_tag]

    allowed = m["posToFeatMapping"].get(upos, [])
    feat_values = m["featureMapping"]
    multi = set(m["multipleFeatureEntries"])

    feats: dict[str, str] = {}
    defaults: set[str] = set()
    if pos_tag in _HUM_POS and "Animacy" in allowed:
        feats["Animacy"] = "Hum"
    for feat, value in m["defaultFeature"].get(upos, {}).items():
        feats.setdefault(feat, value)
        defaults.add(feat)

    def apply(part: str) -> bool:
        for feat in allowed:
            if part in feat_values.get(feat, {}):
                value = feat_values[feat][part]
                if feat in defaults:
                    feats[feat] = value
                    defaults.discard(feat)
                elif feat in feats and feat in multi:
                    feats[feat] += "," + value
                elif feat not in feats:
                    feats[feat] = value
                return True
        return False

    remaining = xpos.split(".")
    remaining.remove(pos_tag)
    for part in remaining:
        if not apply(part) and "-" in part:
            for sub in part.split("-"):
                apply(sub)

    if not feats:
        return "_"
    return "|".join(
        f"{name.replace(' ', '')}={value}"
        for name, value in sorted(feats.items()))


# base[gloss] units in a SEGM string; morpheme brackets look like [-b].
_SEGM_UNIT = re.compile(r"([^\s\[\]]+)\[([^\]]*)\]")


def lemma_of(segm: str) -> str:
    """Best-effort citation form (base[gloss]) from a SEGM string.

    ``i-ni[-b]-la[weigh]-e-a`` yields ``la[weigh]``: bracket groups whose
    content starts with ``-`` are morphemes, as are ones whose base ends
    with ``-`` (an infix boundary, e.g. ``nu-[b]-...``); the base keeps
    only its last hyphen-separated segment. Returns "_" when nothing
    qualifies.
    """
    if segm == "_":
        return "_"
    for match in _SEGM_UNIT.finditer(segm):
        base, gloss = match.groups()
        if gloss.startswith("-") or base.endswith("-"):
            continue
        base = base.rsplit("-", 1)[-1]
        if not base or base == "_":
            continue
        return f"{base}[{gloss}]"
    return "_"
