"""CLI for the conversion layer and standalone validation.

    python3 -m inception_bridge check FILE...
    python3 -m inception_bridge to-conllu P100065.conll
    python3 -m inception_bridge to-tsv P100065.conll
    python3 -m inception_bridge from-conllu P100065.conllu
    python3 -m inception_bridge from-tsv P100065.tsv
    python3 -m inception_bridge roundtrip --format ctsv3 P100065.conll

``check`` validates CDLI-CoNLL outside INCEpTION: structure (columns,
word IDs, HEAD references, headers) plus the SEGM/XPOSTAG slot
alignment, with a per-line report and exit status 1 on any issue.

Output goes to stdout (or -o FILE); conversion problems go to stderr as
a per-line report and exit with status 1. ``from-tsv`` takes the text
ID from --text-id or the file name (TSV carries no text ID itself).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import cdli_conll, formats, project_template, segm
from .cdli_conll import ConversionError
from .passes import PASSES


def _roundtrip(doc, document_format: str, name: str) -> str:
    canonical = cdli_conll.serialize(doc)
    returned = formats.parse_export(
        formats.render(doc, document_format), document_format,
        text_id=doc.text_id, source=name)
    if not returned.extra_comments:
        # document comments do not travel through TSV; the export
        # path restores them from the current source, mirrored here
        returned.extra_comments = list(doc.extra_comments)
    back = cdli_conll.serialize(returned)
    if back != canonical:
        raise ConversionError(name, [cdli_conll.Issue(
            0, f"{document_format} round trip NOT identical")])
    return f"{name}: {document_format} round trip OK " \
           f"({len(doc.tokens)} tokens)\n"


def check_files(paths: list[Path]) -> int:
    """Standalone validator; prints a report per file, 1 on issues."""
    failed = 0
    for path in paths:
        issues: list[str]
        try:
            doc = cdli_conll.parse(path.read_text(encoding="utf-8"),
                                   source=str(path))
        except ConversionError as err:
            issues = [f"line {i.line_no}: {i.message}"
                      for i in err.issues]
            doc = None
        else:
            issues = [issue.message
                      for issue in segm.validate_slots(doc)
                      + cdli_conll.sentence_issues(doc)]
        if issues:
            failed += 1
            print(f"{path}: {len(issues)} issue(s)")
            for line in issues:
                print(f"  {line}")
        else:
            annotated = sum(1 for t in doc.tokens if t.segm != "_")
            print(f"{path}: OK ({len(doc.tokens)} tokens, "
                  f"{annotated} annotated)")
    if failed:
        print(f"{failed} of {len(paths)} file(s) with issues",
              file=sys.stderr)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inception_bridge")
    parser.add_argument("command",
                        choices=("check", "to-conllu", "to-tsv",
                                 "from-conllu", "from-tsv",
                                 "roundtrip", "project-archive"))
    parser.add_argument("file", type=Path, nargs="+")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("-t", "--text-id",
                        help="text ID for from-tsv (default: the file "
                        "name stem)")
    parser.add_argument("-f", "--format", default=formats.CONLLU,
                        choices=sorted(formats.EXTENSIONS),
                        help="transport for roundtrip")
    parser.add_argument("--pass", dest="annotation_pass",
                        choices=sorted(PASSES),
                        help="for project-archive: the pass the "
                        "project is for (with --lookup)")
    parser.add_argument("--lookup",
                        help="for project-archive: address of the "
                        "lookup lists of the site; makes a project "
                        "with the word in parts")
    parser.add_argument("--parts", action="store_true",
                        help="for project-archive: a project with the "
                        "word in parts and every field open")
    args = parser.parse_args(argv)

    if args.command == "check":
        return check_files(args.file)
    if len(args.file) != 1:
        parser.error("exactly one file expected for this command")
    path = args.file[0]

    if args.command == "project-archive":
        if args.output is None:
            parser.error("project-archive needs -o with the zip to write")
        project_managers = \
            project_template.project_managers_of_the_environment()
        args.output.write_bytes(project_template.project_archive(
            path, project_managers, args.annotation_pass, args.lookup,
            args.parts, os.environ.get(
                project_template
                .ENVIRONMENT_VARIABLE_OF_THE_KEY_OF_THE_LOOKUP_LISTS)))
        print(f"{args.output}: project archive with "
              f"{len(project_managers)} manager(s) from "
              f"${project_template.ENVIRONMENT_VARIABLE_OF_THE_PROJECT_MANAGERS}")
        return 0

    text = path.read_text(encoding="utf-8")
    source = str(path)
    text_id = args.text_id or path.stem
    try:
        if args.command == "to-conllu":
            # the derived export: splits into real sentences on
            # SentB=Y markers; the transport payload stays single
            from .convert import to_conllu
            result = to_conllu(cdli_conll.parse(text, source=source),
                               split_sentences=True)
        elif args.command == "to-tsv":
            result = formats.render(
                cdli_conll.parse(text, source=source), formats.TSV)
        elif args.command == "from-conllu":
            result = cdli_conll.serialize(formats.parse_export(
                text, formats.CONLLU, text_id=text_id, source=source))
        elif args.command == "from-tsv":
            result = cdli_conll.serialize(formats.parse_export(
                text, formats.TSV, text_id=text_id, source=source))
        else:
            result = _roundtrip(cdli_conll.parse(text, source=source),
                                args.format, source)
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
