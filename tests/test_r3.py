"""Tests for 1.3.0: --junit XML export and --summary-only stdout view."""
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
from xml.etree import ElementTree as ET

from quiz_grade_parity import VERSION
from quiz_grade_parity.__main__ import render_junit, write_many_new

ROOT = Path(__file__).resolve().parents[1]
CANVAS = ROOT / "examples" / "canvas.xml"
SAME = ROOT / "examples" / "moodle-same.xml"
CHANGED = ROOT / "examples" / "moodle-changed.xml"
UNSUPPORTED = ROOT / "examples" / "canvas-unsupported.xml"


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "quiz_grade_parity", *[str(a) for a in args]],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60,
    )


def parse_junit(path):
    raw = Path(path).read_bytes()
    return ET.fromstring(raw)


def temp_names(folder):
    return sorted(p.name for p in Path(folder).iterdir()
                  if p.name.startswith(".quiz-grade-parity-"))


class R3Tests(unittest.TestCase):
    def test_version_is_1_3_0(self):
        run = cli("--version")
        self.assertEqual(run.returncode, 0)
        self.assertIn("1.3.0", run.stdout)
        self.assertEqual(VERSION, "1.3.0")

    def test_help_lists_junit_and_summary_only(self):
        run = cli("--help")
        self.assertEqual(run.returncode, 0)
        for option in ("--junit", "--summary-only", "--markdown", "--items-csv"):
            self.assertIn(option, run.stdout)

    def test_junit_changed_counts_and_rows_match_report(self):
        base = cli(CANVAS, CHANGED, "--json")
        self.assertEqual(base.returncode, 1)
        report_data = json.loads(base.stdout)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.xml"
            run = cli(CANVAS, CHANGED, "--json", "--junit", target)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stderr, "")
            self.assertEqual(run.stdout, base.stdout)
            root = parse_junit(target)
            self.assertEqual(root.tag, "testsuite")
            s = report_data["summary"]
            self.assertEqual(int(root.attrib["tests"]), s["total"])
            self.assertEqual(int(root.attrib["failures"]), s["different"])
            self.assertEqual(int(root.attrib["skipped"]), s["unsupported"])
            self.assertEqual(root.attrib["errors"], "0")
            cases = root.findall("testcase")
            self.assertEqual(len(cases), s["total"])
            passed = 0
            for case, row in zip(cases, report_data["questions"]):
                self.assertEqual(case.attrib["name"], row["question"])
                if row["status"] == "same":
                    passed += 1
                    self.assertIsNone(case.find("failure"))
                    self.assertIsNone(case.find("skipped"))
                elif row["status"] == "different":
                    failure = case.find("failure")
                    self.assertIsNotNone(failure)
                    self.assertTrue(failure.attrib["message"])
                    self.assertIsNone(case.find("skipped"))
                else:
                    self.assertIsNotNone(case.find("skipped"))
                    self.assertIsNone(case.find("failure"))
            self.assertEqual(
                s["total"], int(root.attrib["failures"]) + int(root.attrib["skipped"]) + passed
            )
            names = [c.attrib["name"] for c in cases]
            self.assertEqual(len(names), s["total"])

    def test_junit_same_report_has_zero_failures_and_skips(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "same.xml"
            run = cli(CANVAS, SAME, "--junit", target)
            self.assertEqual(run.returncode, 0)
            root = parse_junit(target)
            self.assertEqual(root.attrib["errors"], "0")
            self.assertEqual(root.attrib["failures"], "0")
            self.assertEqual(root.attrib["skipped"], "0")
            self.assertEqual(int(root.attrib["tests"]), len(root.findall("testcase")))
            self.assertGreater(int(root.attrib["tests"]), 0)

    def test_junit_unsupported_maps_to_skipped_and_exit_2(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "uns.xml"
            run = cli(UNSUPPORTED, CHANGED, "--json", "--junit", target)
            self.assertEqual(run.returncode, 2)
            data = json.loads(run.stdout)
            self.assertEqual(data["exit_code"], 2)
            root = parse_junit(target)
            self.assertEqual(int(root.attrib["skipped"]), data["summary"]["unsupported"])
            self.assertEqual(int(root.attrib["failures"]), data["summary"]["different"])
            self.assertEqual(root.attrib["errors"], "0")
            skipped_elems = root.findall("testcase/skipped")
            self.assertEqual(len(skipped_elems), data["summary"]["unsupported"])
            for elem in skipped_elems:
                self.assertTrue(elem.attrib["message"])

    def test_junit_input_errors_use_system_err_and_zero_testcases(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "absent.xml"
            target = Path(folder) / "err.xml"
            run = cli(missing, SAME, "--json", "--junit", target)
            self.assertEqual(run.returncode, 2)
            data = json.loads(run.stdout)
            self.assertEqual(data["questions"], [])
            self.assertEqual(len(data["errors"]), 1)
            root = parse_junit(target)
            self.assertEqual(
                (root.attrib["tests"], root.attrib["failures"],
                 root.attrib["skipped"], root.attrib["errors"]),
                ("0", "0", "0", "0"),
            )
            self.assertEqual(root.findall("testcase"), [])
            system_err = root.find("system-err")
            self.assertIsNotNone(system_err)
            self.assertIn("absent.xml", system_err.text or "")

    def test_junit_unit_escapes_markup_and_cleans_xml10_illegal_chars(self):
        bad = "\x00a\x07b\x0bc\ud800\uffff"
        stem = f'Q <script>alert("x")</script> & {bad}'
        data = {
            "questions": [
                {"question": stem, "status": "same"},
                {"question": "D & <", "status": "different",
                 "combinations": 8, "differences": 3},
                {"question": "U", "status": "unsupported", "issues": ["bad <x>\x01"]},
            ],
            "errors": ["file <err> & \x00"],
        }
        text = render_junit(data)
        self.assertNotIn("<script>", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("\x00", text)
        self.assertNotIn("\x07", text)
        root = ET.fromstring(text.encode("utf-8"))
        self.assertEqual(
            (root.attrib["tests"], root.attrib["failures"],
             root.attrib["skipped"], root.attrib["errors"]),
            ("3", "1", "1", "0"),
        )
        expected_name = stem.translate(
            {ord(c): "\ufffd" for c in ("\x00", "\x07", "\x0b", "\ud800", "\uffff")}
        )
        self.assertEqual(root.findall("testcase")[0].attrib["name"], expected_name)
        skip_msg = root.find("testcase/skipped").attrib["message"]
        self.assertNotIn("\x01", skip_msg)
        self.assertIn("<x>", skip_msg)

    def test_junit_end_to_end_unicode_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            left = Path(folder) / "c.xml"
            right = Path(folder) / "m.xml"
            left.write_text(CANVAS.read_text(encoding="utf-8").replace(
                "Pick a primary colour of light.", "颜色 🌐"), encoding="utf-8")
            right.write_text(SAME.read_text(encoding="utf-8").replace(
                "Pick a primary colour of light.", "颜色 🌐"), encoding="utf-8")
            target = Path(folder) / "u.xml"
            run = cli(left, right, "--junit", target)
            self.assertEqual(run.returncode, 0)
            self.assertIn("颜色 🌐".encode("utf-8"), target.read_bytes())
            root = parse_junit(target)
            names = [c.attrib["name"] for c in root.findall("testcase")]
            self.assertIn("颜色 🌐", names)

    def test_junit_suffix_must_be_xml(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("report.txt", "report", "report.xml.bak", "report.XML"):
                with self.subTest(name=name):
                    target = Path(folder) / name
                    run = cli(CANVAS, CHANGED, "--junit", target)
                    self.assertEqual(run.returncode, 2)
                    self.assertEqual(run.stdout, "")
                    self.assertIn(".xml", run.stderr)
                    self.assertFalse(target.exists())
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_junit_refuses_existing_file_and_symlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder) / "existing.xml"
            existing.write_text("sentinel\n", encoding="utf-8")
            run = cli(CANVAS, CHANGED, "--junit", existing)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertEqual(existing.read_text(encoding="utf-8"), "sentinel\n")

            link = Path(folder) / "link.xml"
            dangling = Path(folder) / "dangling.xml"
            try:
                os.symlink(existing, link)
                os.symlink(Path(folder) / "never", dangling)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            for target in (link, dangling):
                with self.subTest(target=target.name):
                    res = cli(CANVAS, CHANGED, "--junit", target)
                    self.assertEqual(res.returncode, 2)
                    self.assertEqual(res.stdout, "")
                    self.assertTrue(target.is_symlink())
            self.assertEqual(existing.read_text(encoding="utf-8"), "sentinel\n")
            self.assertFalse((Path(folder) / "never").exists())
            self.assertEqual(temp_names(folder), [])

    def test_junit_refuses_directory_and_missing_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            dir_target = Path(folder) / "dir.xml"
            dir_target.mkdir()
            run = cli(CANVAS, CHANGED, "--junit", dir_target)
            self.assertEqual(run.returncode, 2)
            self.assertTrue(dir_target.is_dir())

            missing_target = Path(folder) / "no-dir" / "out.xml"
            run2 = cli(CANVAS, CHANGED, "--junit", missing_target)
            self.assertEqual(run2.returncode, 2)
            self.assertEqual(run2.stdout, "")
            self.assertFalse(missing_target.parent.exists())
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["dir.xml"])

    def test_junit_combines_with_markdown_csv_and_keeps_stdout(self):
        for extra in ((), ("--json",)):
            with self.subTest(extra=extra):
                with tempfile.TemporaryDirectory() as folder:
                    base = cli(CANVAS, CHANGED, *extra)
                    md = Path(folder) / "r.md"
                    csv_path = Path(folder) / "r.csv"
                    xml_path = Path(folder) / "r.xml"
                    run = cli(CANVAS, CHANGED, *extra, "--junit", xml_path,
                              "--markdown", md, "--items-csv", csv_path)
                    self.assertEqual(run.returncode, base.returncode)
                    self.assertEqual(run.stdout, base.stdout)
                    self.assertTrue(md.read_text(encoding="utf-8").startswith("# Quiz Grade Parity"))
                    rows = list(csv.reader(io.StringIO(
                        csv_path.read_bytes().decode("utf-8-sig"), newline="")))
                    self.assertEqual(len(rows), len(json.loads(cli(CANVAS, CHANGED, "--json").stdout)["questions"]) + 1)
                    self.assertEqual(len(parse_junit(xml_path).findall("testcase")), len(json.loads(cli(CANVAS, CHANGED, "--json").stdout)["questions"]))

    def test_junit_existing_blocks_markdown_and_csv_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            junit = Path(folder) / "old.xml"
            junit.write_text("keep-xml", encoding="utf-8")
            md = Path(folder) / "new.md"
            csv_path = Path(folder) / "new.csv"
            run = cli(CANVAS, CHANGED, "--markdown", md, "--items-csv", csv_path,
                      "--junit", junit, "--json")
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertFalse(md.exists())
            self.assertFalse(csv_path.exists())
            self.assertEqual(junit.read_text(encoding="utf-8"), "keep-xml")
            self.assertEqual(temp_names(folder), [])
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["old.xml"])

    def test_markdown_failure_blocks_junit(self):
        with tempfile.TemporaryDirectory() as folder:
            md = Path(folder) / "old.md"
            md.write_text("keep-md", encoding="utf-8")
            junit = Path(folder) / "new.xml"
            run = cli(CANVAS, CHANGED, "--markdown", md, "--junit", junit)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertFalse(junit.exists())
            self.assertEqual(md.read_text(encoding="utf-8"), "keep-md")
            self.assertEqual(temp_names(folder), [])

    def test_duplicate_junit_and_markdown_target_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            shared = Path(folder) / "shared.xml"
            run = cli(CANVAS, CHANGED, "--markdown", shared, "--junit", shared)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertFalse(shared.exists())
            self.assertEqual(temp_names(folder), [])

    def test_write_many_new_three_target_rollback_on_last_link(self):
        real_link = os.link
        with tempfile.TemporaryDirectory() as folder:
            targets = [str(Path(folder) / name) for name in ("a.md", "b.csv", "c.xml")]
            calls = []

            def fake_link(src, dst):
                calls.append(dst)
                if len(calls) < 3:
                    return real_link(src, dst)
                raise FileExistsError(errno.EEXIST, "race on junit", dst)

            triples = [("Markdown report", targets[0], "m"),
                       ("report", targets[1], "c"),
                       ("JUnit report", targets[2], "<testsuite/>")]
            with mock.patch("os.link", side_effect=fake_link):
                with self.assertRaises(OSError):
                    write_many_new(triples)
            self.assertEqual(len(calls), 3)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_junit_exit_codes_follow_max_diff_but_failures_stay_real(self):
        base = json.loads(cli(CANVAS, CHANGED, "--json").stdout)
        n = base["summary"]["total_differences"]
        self.assertGreater(n, 0)
        with tempfile.TemporaryDirectory() as folder:
            ok_xml = Path(folder) / "ok.xml"
            ok = cli(CANVAS, CHANGED, "--json", "--max-diff", n, "--junit", ok_xml)
            self.assertEqual(ok.returncode, 0)
            self.assertEqual(json.loads(ok.stdout)["exit_code"], 0)
            self.assertEqual(int(parse_junit(ok_xml).attrib["failures"]),
                             base["summary"]["different"])

            strict_xml = Path(folder) / "strict.xml"
            strict = cli(CANVAS, CHANGED, "--max-diff", 0, "--junit", strict_xml)
            self.assertEqual(strict.returncode, 1)

            uns_xml = Path(folder) / "uns.xml"
            uns = cli(UNSUPPORTED, CHANGED, "--max-diff", 100000, "--junit", uns_xml)
            self.assertEqual(uns.returncode, 2)
            self.assertGreaterEqual(int(parse_junit(uns_xml).attrib["skipped"]), 1)

    def test_summary_only_outputs_only_summary_json_for_all_exit_codes(self):
        summary_keys = {
            "total", "same", "different", "unsupported",
            "total_combinations", "total_differences", "errors",
        }
        for left, right, code in [(CANVAS, SAME, 0), (CANVAS, CHANGED, 1),
                                  (UNSUPPORTED, CHANGED, 2)]:
            full = json.loads(cli(left, right, "--json").stdout)
            for extra in (("--json", "--summary-only"), ("--summary-only",)):
                with self.subTest(left=left.name, extra=extra):
                    run = cli(left, right, *extra)
                    self.assertEqual(run.returncode, code)
                    self.assertEqual(run.stderr, "")
                    parsed = json.loads(run.stdout)
                    self.assertEqual(set(parsed), summary_keys)
                    self.assertEqual(parsed, full["summary"])
                    self.assertNotIn("questions", parsed)

    def test_summary_only_keeps_full_files_and_max_diff_gate(self):
        base = json.loads(cli(CANVAS, CHANGED, "--json").stdout)
        n = base["summary"]["total_differences"]
        self.assertGreater(n, 0)
        with tempfile.TemporaryDirectory() as folder:
            md = Path(folder) / "s.md"
            csv_path = Path(folder) / "s.csv"
            xml_path = Path(folder) / "s.xml"
            run = cli(CANVAS, CHANGED, "--summary-only", "--max-diff", n,
                      "--markdown", md, "--items-csv", csv_path, "--junit", xml_path)
            self.assertEqual(run.returncode, 0, run.stderr)
            summary = json.loads(run.stdout)
            self.assertEqual(summary["total_differences"], n)
            self.assertTrue(md.read_text(encoding="utf-8").startswith("#"))
            rows = list(csv.reader(io.StringIO(
                csv_path.read_bytes().decode("utf-8-sig"), newline="")))
            self.assertEqual(len(rows), base["summary"]["total"] + 1)
            self.assertEqual(int(parse_junit(xml_path).attrib["failures"]), base["summary"]["different"])

            blocked = cli(CANVAS, CHANGED, "--summary-only", "--max-diff", 0)
            self.assertEqual(blocked.returncode, 1)
            self.assertEqual(json.loads(blocked.stdout)["total_differences"], n)

    def test_default_stdout_and_json_key_sets_unchanged(self):
        expected_top = {"scope", "tolerance", "errors", "questions", "summary", "exit_code"}
        normal_keys = {
            "question", "canvas", "moodle", "mode", "status", "combinations",
            "differences", "state_changes", "full_credit_changes",
            "other_score_changes", "examples",
        }
        uns_keys = {
            "question", "canvas", "moodle", "status", "combinations",
            "differences", "issues",
        }
        ch = cli(CANVAS, CHANGED, "--json")
        data = json.loads(ch.stdout)
        self.assertEqual(set(data), expected_top)
        self.assertEqual(set(data["questions"][0]), normal_keys)
        self.assertEqual(set(data["questions"][1]), normal_keys)

        uns = json.loads(cli(UNSUPPORTED, CHANGED, "--json").stdout)
        self.assertEqual(set(uns["questions"][0]), uns_keys)
        self.assertIsNone(uns["questions"][0]["differences"])

        plain = cli(CANVAS, CHANGED)
        self.assertTrue(plain.stdout.startswith("Canvas Classic Quizzes only"))
        with tempfile.TemporaryDirectory() as folder:
            jrun = cli(CANVAS, CHANGED, "--junit", Path(folder) / "side.xml")
            self.assertEqual(jrun.stdout, plain.stdout)
            self.assertEqual(jrun.returncode, plain.returncode)


if __name__ == "__main__":
    unittest.main()