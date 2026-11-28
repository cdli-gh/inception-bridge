"""Conversion layer for the CDLI <-> INCEpTION bridge.

CDLI-CoNLL is canonical at both boundaries; WebAnno TSV 3.3 (or the
legacy CoNLL-U path) is the working format inside INCEpTION. See
docs/CONVENTIONS.md for the contract.
"""

from .cdli_conll import ConversionError, Document, Issue, Token, parse, serialize
from .convert import from_conllu, to_conllu
from .webanno_tsv import from_tsv, to_tsv

__all__ = [
    "ConversionError", "Document", "Issue", "Token",
    "parse", "serialize", "to_conllu", "from_conllu",
    "to_tsv", "from_tsv",
]
