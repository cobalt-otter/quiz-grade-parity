"""Tests for 1.3.0: --items-csv atomic export and --max-diff threshold gating."""
import csv
import errno
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from quiz_grade_parity import VERSION
from quiz_grade_parity.__main__ import CSV_COLUMNS, render_items_csv, write_many_new

ROOT = Path(__file__).resolve().parents[1]
CANVAS = ROOT / "examples" / "canvas.xml"
SAME = ROOT / "examples" / "moodle-same.xml"
CHANGED = ROOT / "examples" / "moodle-changed.xml"
UNSUPPORTED = ROOT / "examples" / "canvas-unsupported.xml"


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "quiz_grade_parity", *map(str, args)],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60,
    )


def parse_csv(path):
    raw = Path(path).read_bytes()
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def temp_names(folder):
    return sorted(p.name for p in Path(folder).iterdir() if p.name.startswith(".quiz-grade-parity-"))


class R2V12Tests(unittest.TestCase):
    def test_version_is_1_2_0(self):
        run = cli("--version")
        self.assertEqual(run.returncode, 0)
        self.assertIn("1.3.0", run.stdout)
        self.assertEqual(VERSION, "1.3.0")

    def test_csv_exact_rows_and_columns_for_changed_example(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "items.csv"
            baseline = cli(CANVAS, CHANGED, "--json")
            run = cli(CANVAS, CHANGED, "--json", "--items-csv", target)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stderr, "")
            self.assertEqual(run.stdout, baseline.stdout)
            rows = parse_csv(target)
            self.assertEqual(rows[0], list(CSV_COLUMNS))
            self.assertEqual(rows[1], [
                "Pick a primary colour of light.", "same", "single",
                "3", "0", "0", "0", "0", "",
            ])
            self.assertEqual(rows[2], [
                "Pick even numbers & avoid odd numbers.", "different", "multiple",
                "8", "3", "1", "2", "3", "",
            ])
            self.assertEqual(len(rows), 3)

    def test_csv_has_single_utf8_bom_and_crlf(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "bom.csv"
            run = cli(CANVAS, CHANGED, "--items-csv", target)
            self.assertEqual(run.returncode, 1)
            raw = target.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf\xef\xbb\xbf"))
            self.assertNotIn("\ufeff", raw.decode("utf-8-sig"))
            self.assertEqual(raw.count(b"\r\n"), 3)
            self.assertTrue(raw.endswith(b"\r\n"))

    def test_csv_for_same_and_input_error_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            ok_csv = Path(folder) / "same.csv"
            run = cli(CANVAS, SAME, "--items-csv", ok_csv)
            self.assertEqual(run.returncode, 0)
            rows = parse_csv(ok_csv)
            self.assertEqual(len(rows), 3)
            self.assertEqual([r[1] for r in rows[1:]], ["same", "same"])

            err_csv = Path(folder) / "error.csv"
            missing = Path(folder) / "absent.xml"
            err = cli(missing, SAME, "--items-csv", err_csv)
            self.assertEqual(err.returncode, 2)
            self.assertEqual(parse_csv(err_csv), [list(CSV_COLUMNS)])

    def test_csv_formula_injection_unit(self):
        stems = ["=1+1", "+SUM(A1:A2)", "-2+3", "@cmd", "\t=1", "  =cmd", "plain=ok"]
        questions = [{
            "question": stem, "status": "same", "mode": "single",
            "combinations": 2, "differences": 0, "full_credit_changes": 0,
            "other_score_changes": 0, "state_changes": 0, "examples": {},
        } for stem in stems]
        questions.append({
            "question": "unsupported", "status": "unsupported", "combinations": 0,
            "differences": None, "issues": ["=bad issue", "second"],
        })
        rows = parse_csv_from_text(render_items_csv({"questions": questions}))
        self.assertEqual([r[0] for r in rows[1:8]], [
            "'=1+1", "'+SUM(A1:A2)", "'-2+3", "'@cmd", "'\t=1", "'  =cmd", "plain=ok",
        ])
        self.assertEqual(rows[8][4], "")
        self.assertEqual(rows[8][8], "'=bad issue; second")

    def test_csv_formula_injection_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            left = Path(folder) / "c.xml"
            right = Path(folder) / "m.xml"
            target = Path(folder) / "inject.csv"
            left.write_text(CANVAS.read_text(encoding="utf-8").replace(
                "Pick a primary colour of light.", "=2+3"), encoding="utf-8")
            right.write_text((ROOT / "examples" / "moodle-same.xml").read_text(encoding="utf-8").replace(
                "Pick a primary colour of light.", "=2+3"), encoding="utf-8")
            run = cli(left, right, "--items-csv", target)
            self.assertEqual(run.returncode, 0)
            self.assertEqual(parse_csv(target)[1][0], "'=2+3")

    def test_csv_suffix_must_be_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("report.txt", "report", "report.csv.bak"):
                with self.subTest(name=name):
                    target = Path(folder) / name
                    run = cli(CANVAS, CHANGED, "--items-csv", target)
                    self.assertEqual(run.returncode, 2)
                    self.assertEqual(run.stdout, "")
                    self.assertIn(".csv", run.stderr)
                    self.assertFalse(target.exists())
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_csv_refuses_existing_regular_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "existing.csv"
            target.write_text("sentinel\n", encoding="utf-8")
            run = cli(CANVAS, CHANGED, "--items-csv", target)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertEqual(target.read_text(encoding="utf-8"), "sentinel\n")
            self.assertEqual(temp_names(folder), [])

    def test_csv_refuses_symlinks_and_dangling_symlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            sentinel = Path(folder) / "sentinel.txt"
            sentinel.write_text("keep", encoding="utf-8")
            link_ok = Path(folder) / "link.csv"
            link_dangling = Path(folder) / "dangling.csv"
            try:
                os.symlink(sentinel, link_ok)
                os.symlink(Path(folder) / "never-created", link_dangling)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            for target in (link_ok, link_dangling):
                with self.subTest(target=target.name):
                    run = cli(CANVAS, CHANGED, "--items-csv", target)
                    self.assertEqual(run.returncode, 2)
                    self.assertEqual(run.stdout, "")
                    self.assertTrue(target.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertFalse((Path(folder) / "never-created").exists())

    def test_csv_refuses_directory_target_and_missing_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            folder_target = Path(folder) / "dir.csv"
            folder_target.mkdir()
            run = cli(CANVAS, CHANGED, "--items-csv", folder_target)
            self.assertEqual(run.returncode, 2)
            self.assertTrue(folder_target.is_dir())

            missing_target = Path(folder) / "missing" / "out.csv"
            run2 = cli(CANVAS, CHANGED, "--items-csv", missing_target)
            self.assertEqual(run2.returncode, 2)
            self.assertFalse(missing_target.parent.exists())
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["dir.csv"])

    def test_csv_and_markdown_together_preserve_stdout_and_exit_code(self):
        with tempfile.TemporaryDirectory() as folder:
            for extra in ((), ("--json",)):
                with self.subTest(extra=extra):
                    tag = "j" if extra else "t"
                    csv_path = Path(folder) / f"both-{tag}.csv"
                    md_path = Path(folder) / f"both-{tag}.md"
                    base = cli(CANVAS, CHANGED, *extra)
                    run = cli(CANVAS, CHANGED, *extra, "--items-csv", csv_path, "--markdown", md_path)
                    self.assertEqual(run.returncode, base.returncode == 1 and 1)
                    self.assertEqual(run.stdout, base.stdout)
                    self.assertTrue(csv_path.read_bytes().startswith(b"\xef\xbb\xbf"))
                    self.assertTrue(md_path.read_text(encoding="utf-8").startswith("#"))

    def test_csv_failure_blocks_markdown_write(self):
        with tempfile.TemporaryDirectory() as folder:
            csv_path = Path(folder) / "exists.csv"
            csv_path.write_text("old", encoding="utf-8")
            md_path = Path(folder) / "new.md"
            run = cli(CANVAS, CHANGED, "--markdown", md_path, "--items-csv", csv_path)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertFalse(md_path.exists())
            self.assertEqual(csv_path.read_text(encoding="utf-8"), "old")
            self.assertEqual(temp_names(folder), [])
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["exists.csv"])

    def test_markdown_failure_blocks_csv_write(self):
        with tempfile.TemporaryDirectory() as folder:
            md_path = Path(folder) / "exists.md"
            md_path.write_text("old md", encoding="utf-8")
            csv_path = Path(folder) / "new.csv"
            run = cli(CANVAS, CHANGED, "--markdown", md_path, "--items-csv", csv_path)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertFalse(csv_path.exists())
            self.assertEqual(md_path.read_text(encoding="utf-8"), "old md")
            self.assertEqual(temp_names(folder), [])

    def test_duplicate_target_and_bad_markdown_parent_leave_no_residue(self):
        with tempfile.TemporaryDirectory() as folder:
            shared = Path(folder) / "shared.csv"
            dup = cli(CANVAS, CHANGED, "--markdown", shared, "--items-csv", shared)
            self.assertEqual(dup.returncode, 2)
            self.assertEqual(dup.stdout, "")
            self.assertFalse(shared.exists())

            csv_path = Path(folder) / "fresh.csv"
            missing_md = Path(folder) / "no-such-dir" / "out.md"
            bad_md = cli(CANVAS, CHANGED, "--markdown", missing_md, "--items-csv", csv_path)
            self.assertEqual(bad_md.returncode, 2)
            self.assertEqual(bad_md.stdout, "")
            self.assertFalse(csv_path.exists())
            self.assertFalse(missing_md.parent.exists())
            self.assertEqual(temp_names(folder), [])

    def test_write_many_new_rolls_back_on_mid_publish_race(self):
        real_link = os.link
        with tempfile.TemporaryDirectory() as folder:
            first = Path(folder) / "one.csv"
            second = Path(folder) / "two.csv"
            calls = []

            def fake_link(src, dst):
                calls.append(dst)
                if len(calls) == 1:
                    return real_link(src, dst)
                raise FileExistsError(errno.EEXIST, "simulated race", dst)

            with mock.patch("os.link", side_effect=fake_link):
                with self.assertRaises(OSError):
                    write_many_new([("CSV", str(first), "a"), ("CSV", str(second), "b")])
            self.assertEqual(len(calls), 2)
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_max_diff_boundaries_on_changed_example(self):
        base = json.loads(cli(CANVAS, CHANGED, "--json").stdout)
        n = base["summary"]["total_differences"]
        self.assertGreater(n, 0)
        for limit, expected in [(n, 0), (n + 1, 0), (n - 1, 1), (0, 1)]:
            with self.subTest(limit=limit):
                run = cli(CANVAS, CHANGED, "--json", "--max-diff", limit)
                self.assertEqual(run.returncode, expected)
                data = json.loads(run.stdout)
                self.assertEqual(data["summary"]["total_differences"], n)
                self.assertEqual(data["exit_code"], expected)

    def test_max_diff_zero_matches_default_exit_codes_and_stdout(self):
        cases = [
            (CANVAS, SAME, 0),
            (CANVAS, CHANGED, 1),
            (UNSUPPORTED, CHANGED, 2),
            (Path("examples") / "absent.xml", SAME, 2),
        ]
        for left, right, code in cases:
            for extra in ((), ("--json",)):
                with self.subTest(left=left.name, extra=extra):
                    base = cli(left, right, *extra)
                    gated = cli(left, right, *extra, "--max-diff", 0)
                    self.assertEqual(base.returncode, code)
                    self.assertEqual(gated.returncode, code)
                    self.assertEqual(gated.stdout, base.stdout)

    def test_max_diff_never_overrides_exit_2(self):
        run = cli(UNSUPPORTED, CHANGED, "--json", "--max-diff", 100000)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["exit_code"], 2)
        missing = cli("examples/absent.xml", SAME, "--json", "--max-diff", 100000)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stdout)["exit_code"], 2)

    def test_max_diff_rejects_invalid_values(self):
        for value in ("-1", "abc", "1.5", ""):
            with self.subTest(value=value):
                run = cli(CANVAS, SAME, "--max-diff", value)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")
                self.assertNotEqual(run.stderr, "")
        run = cli(CANVAS, SAME, "--max-diff")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, "")

    def test_max_diff_with_exports_and_preflight_error(self):
        with tempfile.TemporaryDirectory() as folder:
            csv_path = Path(folder) / "gate.csv"
            md_path = Path(folder) / "gate.md"
            run = cli(CANVAS, CHANGED, "--json", "--max-diff", 3,
                      "--items-csv", csv_path, "--markdown", md_path)
            self.assertEqual(run.returncode, 0)
            self.assertEqual(json.loads(run.stdout)["exit_code"], 0)
            self.assertTrue(csv_path.exists() and md_path.exists())

            md2 = Path(folder) / "never.md"
            blocked = cli(CANVAS, CHANGED, "--max-diff", 3,
                          "--items-csv", csv_path, "--markdown", md2)
            self.assertEqual(blocked.returncode, 2)
            self.assertFalse(md2.exists())

    def test_default_json_keys_and_row_keys_unchanged(self):
        run = cli(CANVAS, CHANGED, "--json")
        self.assertEqual(run.returncode, 1)
        data = json.loads(run.stdout)
        self.assertEqual(set(data), {
            "scope", "tolerance", "errors", "questions", "summary", "exit_code",
        })
        self.assertEqual(set(data["summary"]), {
            "total", "same", "different", "unsupported",
            "total_combinations", "total_differences", "errors",
        })
        self.assertEqual(set(data["questions"][1]), {
            "question", "canvas", "moodle", "mode", "status", "combinations",
            "differences", "state_changes", "full_credit_changes",
            "other_score_changes", "examples",
        })
        self.assertEqual(data["tolerance"], 1e-06)

    def test_default_plain_stdout_and_exit_codes_unchanged(self):
        for left, right, code in [(CANVAS, SAME, 0), (CANVAS, CHANGED, 1), (UNSUPPORTED, CHANGED, 2)]:
            with self.subTest(left=left.name):
                run = cli(left, right)
                self.assertEqual(run.returncode, code)
                self.assertTrue(run.stdout.startswith("Canvas Classic Quizzes only"))
                self.assertIn("[same]" if code == 0 else "[different]", run.stdout)
                self.assertEqual(run.stderr, "")

    def test_help_lists_new_options(self):
        run = cli("--help")
        self.assertEqual(run.returncode, 0)
        for option in ("--items-csv", "--max-diff", "--markdown", "--version"):
            self.assertIn(option, run.stdout)


def parse_csv_from_text(text):
    return list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline="")))


if __name__ == "__main__":
    unittest.main()
