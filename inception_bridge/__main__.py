"""CLI for manual testing of the conversion layer.

    python3 -m inception_bridge to-conllu P100065.conll
    python3 -m inception_bridge from-conllu P100065.conllu
    python3 -m inception_bridge roundtrip P100065.conll

Output goes to stdout (or -o FILE); conversion problems go to stderr as
a per-line report and exit with status 1.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import cdli_conll, convert
from .cdli_conll import ConversionError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inception_bridge")
    parser.add_argument("command",
                        choices=("to-conllu", "from-conllu", "roundtrip"))
    parser.add_argument("file", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)

    text = args.file.read_text(encoding="utf-8")
    try:
        if args.command == "to-conllu":
            result = convert.to_conllu(
                cdli_conll.parse(text, source=str(args.file)))
        elif args.command == "from-conllu":
            result = cdli_conll.serialize(
                convert.from_conllu(text, source=str(args.file)))
        else:
            doc = cdli_conll.parse(text, source=str(args.file))
            canonical = cdli_conll.serialize(doc)
            back = cdli_conll.serialize(
                convert.from_conllu(convert.to_conllu(doc)))
            if back != canonical:
                print(f"{args.file}: round trip NOT identical",
                      file=sys.stderr)
                return 1
            result = f"{args.file}: round trip OK " \
                     f"({len(doc.tokens)} tokens)\n"
    except ConversionError as err:
        print(err, file=sys.stderr)
        return 1

    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        sys.stdout.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
