"""Roles and frames between the site's rules and INCEpTION.

A role or a frame is computed by the rules of the site. The annotation
stores one, as ``Role=`` or ``Frame=`` in MISC, only where a person
reads the text otherwise than the rules do.

For the roles pass the rules' results are shown in INCEpTION, so the
annotator sees them and changes what is wrong. At export a value is
kept for storing only if the person changed it and the rules, run on
the exported annotation, give something else. A case corrected in the
same pass therefore moves the role by itself.
"""

from __future__ import annotations

from typing import Callable

from .cdli_conll import Document
from .three_way_merge import misc_column, misc_items

MISC_KEYS_OF_THE_RULES = {"Role": "role", "Frame": "frame"}


def show_what_the_rules_give(document: Document,
                             words_of_the_rules: list[dict]) -> None:
    """Write the rules' roles and frames into the MISC of the words
    that store none, in the document that goes to INCEpTION."""
    results_by_word = {str(result.get("word")): result
                       for result in words_of_the_rules}
    for token in document.tokens:
        result = results_by_word.get(token.cdli_id)
        if result is None:
            continue
        items = misc_items(token.misc)
        for misc_key, key_of_the_result in MISC_KEYS_OF_THE_RULES.items():
            if result.get(key_of_the_result) and misc_key not in items:
                items[misc_key] = str(result[key_of_the_result])
        token.misc = misc_column(items)


def keep_the_readings_to_store(
        exported: Document, as_sent: Document, base: Document,
        rules_on_the_exported_annotation: Callable[[], list[dict]]
        ) -> list[str]:
    """Leave in the exported document only the roles and frames that
    have to be stored; the lines say what was done, for the provenance.

    * left as it was sent: the word keeps what CDLI stored at import;
    * emptied: nothing is stored, the rules decide;
    * changed to what the rules now give: nothing is stored;
    * changed to something else: stored.

    The rules are asked only when some value was changed.
    """
    sent_by_id = {token.cdli_id: misc_items(token.misc)
                  for token in as_sent.tokens}
    base_by_id = {token.cdli_id: misc_items(token.misc)
                  for token in base.tokens}
    results_of_the_rules: dict[str, dict] | None = None
    notes: list[str] = []

    for token in exported.tokens:
        items = misc_items(token.misc)
        sent = sent_by_id.get(token.cdli_id, {})
        stored_at_import = base_by_id.get(token.cdli_id, {})
        for misc_key, key_of_the_result in MISC_KEYS_OF_THE_RULES.items():
            exported_value = items.get(misc_key)
            if exported_value == sent.get(misc_key):
                value_to_store = stored_at_import.get(misc_key)
            elif not exported_value:
                value_to_store = None
            else:
                if results_of_the_rules is None:
                    results_of_the_rules = {
                        str(result.get("word")): result for result
                        in rules_on_the_exported_annotation()}
                value_of_the_rules = results_of_the_rules.get(
                    token.cdli_id, {}).get(key_of_the_result)
                if exported_value == value_of_the_rules:
                    value_to_store = None
                    notes.append(
                        f"{token.cdli_id} {token.form}: "
                        f"{misc_key}={exported_value} is what the "
                        "rules give now; nothing is stored")
                else:
                    value_to_store = exported_value
                    notes.append(
                        f"{token.cdli_id} {token.form}: "
                        f"{misc_key}={exported_value} stored; the "
                        "rules give "
                        f"{value_of_the_rules or 'nothing'}")
            if value_to_store is None:
                items.pop(misc_key, None)
            else:
                items[misc_key] = value_to_store
        token.misc = misc_column(items)
    return notes
