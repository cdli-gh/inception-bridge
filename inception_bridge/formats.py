"""Transport format dispatch, behind the ``document_format`` switch.

The bridge speaks two transports to INCEpTION: WebAnno TSV 3.3
(``ctsv3``, the format IDs are INCEpTION's own) and the legacy CoNLL-U
path (``conllu``), kept alive until the TSV pilot is stable. The
canonical format at both boundaries stays CDLI-CoNLL either way.
"""

from __future__ import annotations

from . import convert, webanno_tsv
from .cdli_conll import Document

CONLLU = "conllu"
TSV = "ctsv3"

EXTENSIONS = {CONLLU: "conllu", TSV: "tsv"}


def check(document_format: str) -> str:
    if document_format not in EXTENSIONS:
        supported = ", ".join(sorted(EXTENSIONS))
        raise ValueError(
            f"unsupported document_format {document_format!r}; "
            f"supported: {supported}")
    return document_format


def document_name(p_number: str, document_format: str) -> str:
    return f"{p_number}.{EXTENSIONS[check(document_format)]}"


def render(doc: Document, document_format: str,
           layer_schema: int = webanno_tsv.SCHEMA_OF_THE_WHOLE_WORD
           ) -> str:
    """The import payload for INCEpTION in the configured transport.

    ``layer_schema`` 2 writes the word in parts (lemma, bearer,
    morphology, part of speech, labels); only the TSV transport has it.
    """
    if check(document_format) == TSV:
        return webanno_tsv.to_tsv(doc, layer_schema)
    return convert.to_conllu(doc)


def parse_export(text: str, document_format: str, text_id: str,
                 source: str = "<string>",
                 words_as_sent: list[tuple[str, str]] | None = None
                 ) -> Document:
    """Rebuild a CDLI-CoNLL Document from an INCEpTION export.

    ``words_as_sent`` lists the (word ID, form) pairs of the document
    as INCEpTION received it. With it the TSV reader keeps the identity
    of a word whose annotation was deleted or whose ID was edited.
    """
    if check(document_format) == TSV:
        return webanno_tsv.from_tsv(text, text_id, source=source,
                                    words_as_sent=words_as_sent)
    return convert.from_conllu(text, source=source)
