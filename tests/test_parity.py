import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from quiz_grade_parity.__main__ import compare, grade, report
from quiz_grade_parity.inputs import Item, MAX_BYTES

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CANVAS = (EXAMPLES / "canvas.xml").read_text()
MOODLE = (EXAMPLES / "moodle-same.xml").read_text()


class Parity(unittest.TestCase):
    def run_pair(self, canvas=CANVAS, moodle=MOODLE):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(canvas=Path(tmp) / "a", moodle=Path(tmp) / "b")
            paths.canvas.write_text(canvas)
            paths.moodle.write_text(moodle)
            return report(paths)

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-m", "quiz_grade_parity", *args, "--json"],
                                cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.stderr, "")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, data["exit_code"])
        return data

    def test_reordered_and_wrapped(self):
        data = self.cli(EXAMPLES / "canvas.xml", EXAMPLES / "moodle-same.xml")
        self.assertEqual(data["exit_code"], 0)
        self.assertEqual([q["combinations"] for q in data["questions"]], [3, 8])
        self.assertEqual(data["questions"][1]["question"], "Pick even numbers & avoid odd numbers.")

    def test_penalty_loss(self):
        data = self.cli(EXAMPLES / "canvas.xml", EXAMPLES / "moodle-changed.xml")
        self.assertEqual(data["exit_code"], 1)
        row = data["questions"][1]
        self.assertEqual((row["differences"], row["full_credit_changes"], row["other_score_changes"]),
                         (3, 1, 2))
        partial = row["examples"]["other_score_changes"]
        self.assertEqual(partial["selected"], ["Five", "Four"])
        self.assertEqual(partial["canvas"], {"score": 0, "state": "wrong"})
        self.assertEqual(partial["moodle"], {"score": 0.5, "state": "partial"})
        self.assertEqual(row["examples"]["full_credit_changes"]["moodle"]["state"], "full")

    def test_partial_credit_change_without_state_change(self):
        # A -60% penalty keeps every grade state intact, including select-all.
        target = (MOODLE.replace('fraction="-50"', 'fraction="-60"')
                  .replace('fraction="50"', 'fraction="60"', 1)
                  .replace('fraction="50"', 'fraction="40"', 1))
        row = self.run_pair(moodle=target)["questions"][1]
        self.assertEqual(row["differences"], 3)
        self.assertEqual(row["state_changes"], 0)
        self.assertEqual(row["full_credit_changes"], 0)
        witness = row["examples"]["other_score_changes"]
        self.assertEqual(witness["canvas"], {"score": 0.5, "state": "partial"})
        self.assertEqual(witness["moodle"], {"score": 0.6, "state": "partial"})

    def test_unknown_rules_take_priority(self):
        data = self.cli(EXAMPLES / "canvas-unsupported.xml", EXAMPLES / "moodle-changed.xml")
        self.assertEqual(data["exit_code"], 2)
        self.assertEqual([q["status"] for q in data["questions"]], ["unsupported", "different"])

    def test_single_negative_credit(self):
        row = self.run_pair(moodle=MOODLE.replace('fraction="0"', 'fraction="-25"', 1))["questions"][0]
        self.assertEqual(row["differences"], 1)
        self.assertEqual(row["state_changes"], 0)
        self.assertEqual(row["examples"]["other_score_changes"]["moodle"]["score"], -0.25)

    def test_single_key_change(self):
        moved = MOODLE.replace('fraction="100"', 'fraction="0"').replace('fraction="0"', 'fraction="100"', 1)
        self.assertEqual(self.run_pair(moodle=moved)["questions"][0]["full_credit_changes"], 2)

    def test_rounding_does_not_mask_state_change(self):
        for percent, code in [("99.999967", 0), ("99.9999", 1), ("99.9998", 1)]:
            data = self.run_pair(moodle=MOODLE.replace('fraction="100"', f'fraction="{percent}"'))
            self.assertEqual(data["exit_code"], code)
        data = self.run_pair(moodle=MOODLE.replace('fraction="0"', 'fraction="0.0001"', 1))
        self.assertEqual(data["questions"][0]["state_changes"], 1)

    def test_thirds_and_clamping(self):
        a = Item("q", "a", "multiple", dict.fromkeys("abc", Fraction(1, 3)))
        b = Item("q", "b", "multiple", dict.fromkeys("abc", Fraction("0.3333333")))
        self.assertEqual(compare("q", [a], [b])["status"], "same")
        b.weights.update(a=Fraction(1), b=Fraction(1), c=Fraction(-1))
        self.assertEqual(grade(b, "ab"), (1, "full"))
        self.assertEqual(grade(b, "c"), (0, "wrong"))

    def test_option_limit(self):
        for n, status in [(12, "same"), (13, "unsupported")]:
            item = Item("q", "a", "multiple", {str(i): Fraction(1, n) for i in range(n)})
            row = compare("q", [item], [item])
            self.assertEqual(row["status"], status)
            self.assertEqual(row["combinations"], 4096 if n == 12 else 0)

    def test_feedback_only(self):
        extra = ('<respcondition continue="Yes"><conditionvar><other/></conditionvar>'
                 '<displayfeedback feedbacktype="Response" linkrefid="general_fb"/></respcondition>')
        src = CANVAS.replace("</outcomes>", "</outcomes>" + extra)
        self.assertEqual(self.run_pair(canvas=src)["exit_code"], 0)
        self.assertEqual(self.run_pair(canvas=src.replace("<other/>", "<setvar/>"))["exit_code"], 2)

    def test_canvas_closed_subset(self):
        for old, new in [
            ("question_type", "not_question_type"),
            ("multiple_choice_question", "essay_question"),
            ('rcardinality="Single"', 'rcardinality="Multiple"'),
            ('respident="response1"', 'respident="missing"'),
            ('ident="2"', 'ident="1"'),
            (">3</varequal>", ">2</varequal>"),
            (">1</varequal>", ">99</varequal>"),
            ("<and>", '<and extra="1">'),
            ("<and>", "<and><or/>"),
            ("<not>", "<not><varsubset/>"),
            ('<setvar ', '<setvar value="1" '),
            (">100</setvar>", ">80</setvar>"),
            ("</resprocessing>", "<respcondition/></resprocessing>"),
            ("</setvar>", "</setvar><setvar/>"),
            ("<render_choice>", '<render_choice maxnumber="1">'),
            ("Cyan", "Yellow"),
        ]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, CANVAS)
                self.assertEqual(self.run_pair(canvas=CANVAS.replace(old, new, 1))["exit_code"], 2)

    def test_missing_required_negation(self):
        start, end = CANVAS.index("<not>"), CANVAS.index("</not>") + len("</not>")
        self.assertEqual(self.run_pair(canvas=CANVAS[:start] + CANVAS[end:])["exit_code"], 2)

    def test_moodle_closed_subset(self):
        for old, new in [("Cyan", "Yellow"), ("Yellow", "Blue"), ("Red", ""),
                         ("Red", "&lt;img src='test'/&gt;Red"),
                         ("<single>true</single>", "<single>false</single>"),
                         ("<single>true</single>", ""), ("<single>false", "<single>maybe"),
                         ('fraction="50"', 'fraction="NaN"'), ('fraction="50"', ""),
                         ('fraction="50"', 'fraction="101"'), ("multichoice", "essay"),
                         ("<questiontext ", "<questiontext bogus='1'><file/></questiontext><questiontext ")]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, MOODLE)
                self.assertEqual(self.run_pair(moodle=MOODLE.replace(old, new, 1))["exit_code"], 2)

    def test_ambiguous_and_missing_stems(self):
        quiz = ET.fromstring(MOODLE)
        quiz.append(quiz[-1])
        duplicate = self.run_pair(moodle=ET.tostring(quiz, encoding="unicode"))
        self.assertIn("ambiguous moodle question stem", duplicate["questions"][0]["issues"])
        missing = self.run_pair(moodle=MOODLE.replace("Pick a primary", "Name a primary"))
        self.assertEqual(len(missing["questions"]), 3)
        self.assertEqual(missing["exit_code"], 2)

    def test_input_errors(self):
        for xml in ["<bad>", "<quiz/>", "x" * (MAX_BYTES + 1),
                    '<!DOCTYPE quiz [<!ENTITY a "red">]>' + MOODLE[MOODLE.index("<quiz>"):]]:
            data = self.run_pair(moodle=xml)
            self.assertEqual(data["exit_code"], 2)
            self.assertTrue(data["errors"])
        data = self.cli(EXAMPLES / "absent.xml", EXAMPLES / "moodle-same.xml")
        self.assertEqual(data["exit_code"], 2)
        self.assertTrue(data["errors"])


if __name__ == "__main__":
    unittest.main()
