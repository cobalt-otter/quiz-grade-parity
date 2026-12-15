"""Run the public module exactly as a teacher or a script would."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "examples/canvas.xml"
UNKNOWN = "examples/canvas-unsupported.xml"
SAME = "examples/moodle-same.xml"
CHANGED = "examples/moodle-changed.xml"


def cli(*args, **env):
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "quiz_grade_parity", *args],
        cwd=ROOT, env={**os.environ, **env}, capture_output=True, encoding="utf-8",
    )


class CommandLine(unittest.TestCase):
    def test_first_run_provides_a_working_example(self):
        for args, code in [((), 2), (("--help",), 0)]:
            with self.subTest(args=args):
                result = cli(*args, COLUMNS="60")
                self.assertEqual(result.returncode, code)
                usage = result.stderr if code else result.stdout
                self.assertIn("python3 -m quiz_grade_parity", usage)
                self.assertIn(SOURCE, usage)
                self.assertIn(CHANGED, usage)
                self.assertNotIn("__main__.py", usage)

    def test_file_error_is_not_a_bank_of_missing_questions(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "incomplete.xml"
            target.write_bytes(b"<quiz>\n  <question")
            result = cli(SOURCE, target, "--json")
            self.assertEqual(result.returncode, 2)
            data = json.loads(result.stdout)
            self.assertEqual(data["questions"], [])
            self.assertEqual(len(data["errors"]), 1)
            self.assertIn(target.name, data["errors"][0])
            self.assertIn("line 2", data["errors"][0])
            self.assertIn("Moodle", data["errors"][0])
            self.assertIn("export", data["errors"][0].lower())

    def test_both_input_failures_are_identified_in_one_run(self):
        result = cli(SAME, SOURCE, "--json")
        self.assertEqual(result.returncode, 2)
        errors = json.loads(result.stdout)["errors"]
        self.assertEqual(len(errors), 2)
        self.assertIn("moodle-same.xml", errors[0])
        self.assertIn("canvas.xml", errors[1])
        self.assertIn("first", errors[0].lower())
        self.assertIn("second", errors[1].lower())

    def test_json_preserves_non_ascii_text_in_a_restricted_locale(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name in (SOURCE, CHANGED):
                path = Path(folder) / Path(name).name
                xml = (ROOT / name).read_text(encoding="utf-8")
                path.write_text(xml.replace("Four", "四 🌐"), encoding="utf-8")
                paths.append(path)
            result = cli(*paths, "--json", PYTHONIOENCODING="ascii")
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.returncode, 1)
            examples = json.loads(result.stdout)["questions"][1]["examples"]
            self.assertIn("四 🌐", examples["full_credit_changes"]["selected"])
