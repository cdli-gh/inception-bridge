"""Skeleton CDLI-CoNLL from ATF, for texts that were transliterated but
never tokenised.

When an artifact has no stored annotation the bridge falls back to the
ATF and generates the word list (FORM column) with everything else "_";
annotators then fill SEGM/XPOS in INCEpTION. The ID scheme follows the
established atf2conll-convertor rules: surface codes o/r/t/b/l/ri,
`@surface X`/`@face X` use X, `@seal N` becomes sN, `@envelope`
prefixes e (so er.2.1 = envelope reverse), `@column N` adds a colN
component, line labels keep their primes, `($ ... $)` spans are
dropped, and `# [ ] < > ! ?` are stripped from forms.
"""

from __future__ import annotations

from .cdli_conll import ConversionError, Document, Issue, Token

_FORM_STRIP = str.maketrans("", "", "#[]<>!?")

_SURFACES = {"obverse": "o", "reverse": "r", "top": "t", "bottom": "b",
             "left": "l", "right": "ri"}


def skeleton_from_atf(atf: str, text_id: str,
                      source: str = "<atf>") -> Document:
    """Tokenise one ATF text into an unannotated Document."""
    issues: list[Issue] = []
    tokens: list[Token] = []
    surface = ""
    envelope = ""
    column = ""
    in_text = False

    for line_no, raw in enumerate(atf.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        words = line.split(" ")

        if line.startswith("&"):
            if in_text:
                issues.append(Issue(
                    line_no, "second text in ATF payload; expected only "
                    + text_id))
                break
            found = words[0].lstrip("&")
            if found != text_id:
                issues.append(Issue(
                    line_no, f"ATF is for {found!r}, expected {text_id}"))
            in_text = True
            continue

        if line.startswith("@"):
            keyword = words[0].lstrip("@")
            if keyword in _SURFACES:
                if keyword == "bottom" and len(words) > 1:
                    column = "b" + words[-1]
                else:
                    surface = _SURFACES[keyword]
                    column = ""
            elif keyword in ("surface", "face"):
                surface = words[-1]
                column = ""
            elif keyword == "seal":
                surface = "s" + words[-1]
                envelope = ""
                column = ""
            elif keyword == "envelope":
                envelope = "e"
            elif keyword == "column":
                column = "col" + words[-1]
            # @tablet, @object etc. carry no position information
            continue

        if line.startswith(("#", "$", "=", ">")):
            continue  # comments, state lines, translations, links

        if not line[0].isdigit():
            continue

        line_label = words[0].rstrip(".")
        dropping = False
        word_index = 0
        for word in words[1:]:
            if word == "($":
                dropping = True
                continue
            if word == "$)":
                dropping = False
                continue
            if dropping or not word:
                continue
            form = word.translate(_FORM_STRIP)
            if not form:
                continue
            word_index += 1
            parts = [envelope + surface] if not column else \
                [envelope + surface, column]
            parts += [line_label, str(word_index)]
            tokens.append(Token(cdli_id=".".join(parts), form=form))

    if not tokens:
        issues.append(Issue(0, "no transliteration lines found in ATF"))

    seen: set[str] = set()
    for token in tokens:
        if token.cdli_id in seen:
            issues.append(Issue(
                0, f"generated duplicate word ID {token.cdli_id} "
                "(unlabelled surface or repeated line number?)"))
        seen.add(token.cdli_id)

    if issues:
        raise ConversionError(source, issues)
    return Document(text_id=text_id, tokens=tokens)
