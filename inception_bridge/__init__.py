"""Conversion layer for the CDLI <-> INCEpTION bridge.

CDLI-CoNLL is canonical at both boundaries; CoNLL-U is the working
format inside INCEpTION. See docs/CONVENTIONS.md for the contract.
"""

from .cdli_conll import ConversionError, Document, Issue, Token, parse, serialize
from .convert import from_conllu, to_conllu

__all__ = [
    "ConversionError", "Document", "Issue", "Token",
    "parse", "serialize", "to_conllu", "from_conllu",
]
