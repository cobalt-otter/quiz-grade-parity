import unittest
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory

from quiz_grade_parity.__main__ import report
from tests.test_parity import CANVAS, MOODLE


class Structure(unittest.TestCase):
    def check_change(self, side, old, new, expected=2):
        with TemporaryDirectory() as folder:
            paths = SimpleNamespace(canvas=Path(folder) / "c", moodle=Path(folder) / "m")
            for key, xml in (("canvas", CANVAS), ("moodle", MOODLE)):
                if key == side:
                    self.assertIn(old, xml)
                    xml = xml.replace(old, new, 1)
                getattr(paths, key).write_text(xml)
            self.assertEqual(report(paths)["exit_code"], expected)

    def test_unknown_canvas_scoring(self):
        for old, new in [
            ('<item ', '<item scoring="ExactMatch" '),
            ("</qtimetadata>", "<qtimetadatafield><fieldlabel>scoring_algorithm</fieldlabel>"
                               "<fieldentry>ExactMatch</fieldentry></qtimetadatafield></qtimetadata>"),
            ("</itemmetadata>", "<extraScore/></itemmetadata>"),
            ("</assessment>", "<resprocessing/></assessment>"),
            ("</item>", "<itemfeedback><setvar/></itemfeedback></item>"),
        ]:
            with self.subTest(new=new):
                self.check_change("canvas", old, new)

    def test_unknown_moodle_scoring(self):
        for old, new in [
            ('<question type="multichoice"', '<question scoringmode="allornothing" type="multichoice"'),
            ('<answer ', '<answer formula="12" '),
            ('</category>', '<question type="essay"/></category>'),
            ('</answer>', '<feedback><answer/></feedback></answer>'),
        ]:
            with self.subTest(new=new):
                self.check_change("moodle", old, new)

    def test_valid_line_break(self):
        self.check_change("moodle", "Pick a primary", "Pick&lt;br/&gt;a primary", 0)

    def test_assessment_metadata(self):
        meta = ("<qtimetadata><qtimetadatafield><fieldlabel>cc_maxattempts</fieldlabel>"
                "<fieldentry>1</fieldentry></qtimetadatafield></qtimetadata>")
        self.check_change("canvas", "<section ", meta + "<section ", 0)
        self.check_change("canvas", "<section ", meta.replace("cc_maxattempts", "qmd_scoretype") + "<section ")
