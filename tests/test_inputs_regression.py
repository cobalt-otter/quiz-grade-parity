"""Regressions for pairing and conservative handling of incomplete exports."""
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

from quiz_grade_parity.__main__ import report
from tests.test_parity import CANVAS, EXAMPLES, MOODLE

CHANGED = (EXAMPLES / "moodle-changed.xml").read_text(encoding="utf-8")
STEM = "Pick a primary colour of light."


class InputRegressions(unittest.TestCase):
    def pair(self, canvas=CANVAS, moodle=MOODLE):
        with TemporaryDirectory() as tmp:
            paths = SimpleNamespace(canvas=Path(tmp) / "left", moodle=Path(tmp) / "right")
            for side, xml in (("canvas", canvas), ("moodle", moodle)):
                getattr(paths, side).write_bytes(xml.encode() if isinstance(xml, str) else xml)
            return report(paths)

    def test_canonical_equivalence_after_html_decoding(self):
        canvas = CANVAS.replace(STEM, "Café?").replace("Red", "résumé")
        moodle = MOODLE.replace(STEM, "Cafe&amp;#x301;?").replace("Red", "re\u0301sume\u0301")
        data = self.pair(canvas, moodle)
        self.assertEqual(data["exit_code"], 0)
        self.assertEqual(data["questions"][0]["combinations"], 3)

    def test_case_and_compatibility_characters_stay_distinct(self):
        for answer in ("red", "Ｒed"):
            with self.subTest(answer=answer):
                row = self.pair(moodle=MOODLE.replace("Red", answer))["questions"][0]
                self.assertEqual(row["status"], "unsupported")
                self.assertEqual(row["moodle_only"], [answer])

    def test_canonically_duplicate_options_and_stems_are_ambiguous(self):
        canvas, moodle = (xml.replace("Red", "é").replace("Cyan", "e\u0301")
                          for xml in (CANVAS, MOODLE))
        row = self.pair(canvas, moodle)["questions"][0]
        self.assertEqual(row["status"], "unsupported")
        self.assertEqual(len(row["issues"]), 2)
        repeated = (MOODLE.replace(STEM, "Café?")
                    .replace("Pick even numbers &amp;amp; avoid odd numbers.", "Cafe\u0301?"))
        row = self.pair(CANVAS.replace(STEM, "Café?"), repeated)["questions"][0]
        self.assertIn("ambiguous moodle question stem", row["issues"])

    def test_category_metadata_is_skipped_but_question_data_is_flagged(self):
        marker = "</category><info format='html'><text>Notes</text></info><idnumber/>"
        self.assertEqual(self.pair(moodle=MOODLE.replace("</category>", marker))["exit_code"], 0)
        for field in ("<single>true</single>", "<answer fraction='100'><text>A</text></answer>",
                      "<questiontext><text>Additional question</text></questiontext>"):
            with self.subTest(field=field):
                data = self.pair(moodle=CHANGED.replace("</category>", marker + field))
                self.assertEqual(data["exit_code"], 2)
                self.assertCountEqual([q["status"] for q in data["questions"]],
                                      ["unsupported", "same", "different"])

    def test_indented_single_flags_preserve_both_grading_modes(self):
        for yes, no in (("true", "false"), ("1", "0")):
            with self.subTest(yes=yes, no=no):
                xml = (CHANGED.replace("<single>true</single>", f"<single>\n  {yes}\n</single>")
                       .replace("<single>false</single>", f"<single>\t{no} </single>"))
                data = self.pair(moodle=xml)
                self.assertEqual(data["exit_code"], 1)
                first, second = data["questions"]
                self.assertEqual((first["mode"], first["combinations"]), ("single", 3))
                self.assertEqual((second["mode"], second["differences"]), ("multiple", 3))

    def test_ambiguous_single_flags_still_require_review(self):
        for value in (" ", "tr ue", "0 1", "<text>true</text>", "true<text/>"):
            with self.subTest(value=value):
                xml = CHANGED.replace("<single>true</single>", f"<single>{value}</single>")
                data = self.pair(moodle=xml)
                self.assertEqual(data["exit_code"], 2)
                self.assertEqual(data["questions"][0]["status"], "unsupported")
                self.assertEqual(data["questions"][1]["differences"], 3)

    def test_unknown_text_attributes_cannot_override_parent(self):
        for old, new in [("<text>&lt;p&gt;Red", "<text fraction='0'>&lt;p&gt;Red"),
                         ("<text>&lt;p&gt;Pick a", "<text format='plain_text'>&lt;p&gt;Pick a")]:
            with self.subTest(new=new):
                data = self.pair(moodle=CHANGED.replace(old, new))
                self.assertEqual(data["exit_code"], 2)
                self.assertEqual(data["questions"][1]["differences"], 3)

    def test_invalid_html_references_must_not_disappear(self):
        for reference in ("&amp;#1;", "&amp;#xFFFF;"):
            with self.subTest(reference=reference):
                data = self.pair(moodle=CHANGED.replace("Red", "Re" + reference + "d"))
                self.assertEqual(data["exit_code"], 2)
                self.assertIn("character reference", data["questions"][0]["issues"][0])
                self.assertEqual(data["questions"][1]["differences"], 3)
        valid = MOODLE.replace("Red", "R&amp;#101;d")
        self.assertEqual(self.pair(moodle=valid)["exit_code"], 0)

    def test_scoring_nodes_in_canvas_feedback(self):
        for extra, expected in (("<material><mattext>Notes</mattext></material>", 0),
                                ("<respcondition continue='No'/>", 2),
                                ("<decvar varname='SCORE'/>", 2)):
            with self.subTest(extra=extra):
                xml = CANVAS.replace("</item>", f"<itemfeedback>{extra}</itemfeedback></item>", 1)
                self.assertEqual(self.pair(canvas=xml)["exit_code"], expected)

    def test_zip_diagnosis_is_based_on_contents(self):
        archive = BytesIO()
        with ZipFile(archive, "w") as output:
            output.writestr("assessment.xml", CANVAS)
        data = self.pair(canvas=archive.getvalue())
        self.assertEqual(data["exit_code"], 2)
        self.assertIn("unzip", data["errors"][0].lower())
        self.assertIn("XML", data["errors"][0])
        broken = self.pair(canvas=b"\xff\xff")
        self.assertEqual(broken["exit_code"], 2)
        self.assertNotIn("unzip", broken["errors"][0].lower())
