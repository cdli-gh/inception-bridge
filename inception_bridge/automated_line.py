"""The ``#automated annotation`` line of a CDLI-CoNLL file.

The line says which layers of the text no person has checked yet:
``#automated annotation: POS; morph``. A line that names no layer
stands for every layer. A pass that is checked takes its layers off
the line, and a line with nothing left on it goes.
"""

from __future__ import annotations

import re

from .passes import NAMES_OF_EVERY_LAYER_ON_THE_AUTOMATED_LINE

LINE_PREFIX = "#automated annotation"
LINE_PATTERN = re.compile(r"#\s*automated[\s_]annotation\b", re.IGNORECASE)
SEPARATOR_OF_THE_NAMES = "; "


def is_the_automated_line(comment: str) -> bool:
    return LINE_PATTERN.search(comment) is not None


def layers_named_on(comment: str) -> list[str]:
    """The layers a line names; every layer when it names none."""
    _, separator, names = comment.partition(":")
    named = [name.strip() for name in names.split(";") if name.strip()]
    if not separator or not named:
        return list(NAMES_OF_EVERY_LAYER_ON_THE_AUTOMATED_LINE)
    return named


def comments_after_a_checked_pass(comments: list[str],
                                  layers_checked: tuple[str, ...]
                                  ) -> list[str]:
    checked = {name.lower() for name in layers_checked}
    comments_after: list[str] = []
    for comment in comments:
        if not is_the_automated_line(comment):
            comments_after.append(comment)
            continue
        layers_left = [name for name in layers_named_on(comment)
                       if name.lower() not in checked]
        if layers_left:
            comments_after.append(
                LINE_PREFIX + ": "
                + SEPARATOR_OF_THE_NAMES.join(layers_left))
    return comments_after
