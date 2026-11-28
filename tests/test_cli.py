import contextlib
import io
import unittest
from pathlib import Path

from inception_bridge.__main__ import main

DATA = Path(__file__).parent / "data"


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = main(list(argv))
    return status, out.getvalue(), err.getvalue()


class CheckCommandTests(unittest.TestCase):
    def test_clean_file_passes(self):
        status, out, _ = run_cli(
            "check", str(DATA / "golden" / "literary_crossline.conll"))
        self.assertEqual(status, 0)
        self.assertIn("OK (5 tokens, 5 annotated)", out)

    def test_corrupt_file_reports_and_fails(self):
        status, out, err = run_cli(
            "check", str(DATA / "invalid" / "P100149.conll"))
        self.assertEqual(status, 1)
        self.assertIn("issue(s)", out)
        self.assertIn("1 of 1 file(s) with issues", err)

    def test_slot_mismatch_reported(self):
        status, out, _ = run_cli(
            "check", str(DATA / "P100065.conll"))
        self.assertEqual(status, 1)
        self.assertIn("o.3.3", out)
        self.assertIn("slot", out)

    def test_multiple_files_one_bad(self):
        status, out, err = run_cli(
            "check",
            str(DATA / "golden" / "near_empty.conll"),
            str(DATA / "invalid" / "P100159.conll"))
        self.assertEqual(status, 1)
        self.assertIn("OK (1 tokens", out)
        self.assertIn("1 of 2 file(s) with issues", err)

    def test_roundtrip_command_still_takes_one_file(self):
        status, out, _ = run_cli(
            "roundtrip", "-f", "ctsv3",
            str(DATA / "golden" / "literary_crossline.conll"))
        self.assertEqual(status, 0)
        self.assertIn("round trip OK", out)


if __name__ == "__main__":
    unittest.main()
