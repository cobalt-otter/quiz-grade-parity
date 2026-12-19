"""Scoring boundaries and the public comparison row, independent of XML parsing."""
import json
import unittest
from fractions import Fraction

from quiz_grade_parity.__main__ import EPS, LIMIT, compare, grade
from quiz_grade_parity.inputs import Item


class ScoringRegression(unittest.TestCase):
    def test_identical_keys_cover_all_selections_but_swapped_credits_differ(self):
        weights = {str(i): Fraction(1 if i < 2 else -1, 2) for i in range(12)}
        a = Item("q", "a", "multiple", weights)
        b = Item("q", "b", "multiple", dict(reversed(list(weights.items()))))
        row = compare("q", [a], [b])
        self.assertEqual((row["status"], row["combinations"]), ("same", 4096))
        self.assertEqual((row["differences"], row["examples"]), (0, {}))
        b.weights["0"], b.weights["2"] = b.weights["2"], b.weights["0"]
        changed = compare("q", [a], [b])
        self.assertEqual(changed["status"], "different")
        self.assertEqual(changed["examples"]["other_score_changes"]["selected"], ["0"])
        self.assertEqual(changed["examples"]["full_credit_changes"]["selected"], ["0", "1"])

    def test_single_signed_score_tolerance_and_grade_boundaries(self):
        # One unit at the last supported digit of a Moodle percentage.
        step = Fraction(1, 10**14)
        self.assertEqual(EPS, Fraction(1, 10**6))
        for option, value, state, differences, state_changes in [
            ("X", -EPS - step, "wrong", 1, 0),
            ("X", -EPS, "wrong", 0, 0),
            ("X", EPS - step, "wrong", 0, 0),
            ("X", EPS, "partial", 1, 1),
            ("Y", 1 - EPS, "partial", 1, 1),
            ("Y", 1 - EPS + step, "full", 0, 0),
        ]:
            with self.subTest(option=option, value=value):
                a = Item("q", "a", "single", {"X": Fraction(0), "Y": Fraction(1)})
                b = Item("q", "b", "single", {**a.weights, option: value})
                self.assertEqual(grade(b, [option]), (value, state))
                row = compare("q", [a], [b])
                self.assertEqual(row["combinations"], 2)
                self.assertEqual(row["differences"], differences)
                self.assertEqual(row["state_changes"], state_changes)
                self.assertEqual(row["full_credit_changes"], state_changes if option == "Y" else 0)

    def test_single_choices_are_not_subject_to_the_subset_limit(self):
        weights = dict.fromkeys("ABCDEFGHIJKLM", Fraction(0))
        weights["A"] = Fraction(1)
        a = Item("q", "a", "single", weights)
        b = Item("q", "b", "single", {**weights, "M": Fraction(-1, 4)})
        row = compare("q", [a], [b])
        self.assertEqual(row["combinations"], 13)
        self.assertEqual(row["differences"], 1)
        self.assertEqual(row["examples"]["other_score_changes"]["selected"], ["M"])

    def test_only_the_complete_set_crosses_the_full_credit_boundary(self):
        # Each individual difference is tiny. All 12 together total exactly EPS.
        self.assertEqual(LIMIT, 12)
        options = [f"Option {i:02}" for i in range(12)]
        a = Item("q", "a", "multiple", dict.fromkeys(options, Fraction(1, 12)))
        b = Item("q", "b", "multiple", dict.fromkeys(options, Fraction("0.08333325")))
        row = compare("q", [a], [b])
        self.assertEqual(row["combinations"], 4096)
        self.assertEqual(row["differences"], 1)
        self.assertEqual(row["state_changes"], 1)
        witness = row["examples"]["full_credit_changes"]
        self.assertEqual(witness["selected"], options)
        self.assertEqual(witness["moodle"], {"score": 0.999999, "state": "partial"})
        b.weights[options[-1]] += Fraction(1, 10**14)
        self.assertEqual(compare("q", [a], [b])["status"], "same")

    def test_clamp_once_after_all_selected_weights_are_added(self):
        # Selecting ABC cancels a leading penalty, selecting BCD offsets an overshoot.
        half, credit, penalty = Fraction(1, 2), Fraction(6, 10), Fraction(-7, 10)
        a = Item("q", "a", "multiple", {"A": -half, "B": half, "C": half, "D": -half})
        b = Item("q", "b", "multiple", {"A": penalty, "B": credit, "C": credit, "D": penalty})
        for selection in ("ABC", "BCD"):
            self.assertEqual(grade(b, selection), (Fraction(1, 2), "partial"))
        row = compare("q", [a], [b])
        self.assertEqual(row["differences"], 2)  # B and C alone.
        self.assertEqual(row["state_changes"], 0)

    def test_json_counts_and_smallest_witnesses_ignore_option_order(self):
        half = Fraction(1, 2)
        a = Item("q", "a", "multiple", {"D": -half, "C": -half, "B": half, "A": half})
        b = Item("q", "b", "multiple", {"B": half, "D": Fraction(0), "A": half, "C": Fraction(0)})
        row = json.loads(json.dumps(compare("q", [a], [b]), allow_nan=False))
        self.assertEqual(row, {
            "question": "q", "canvas": ["a"], "moodle": ["b"],
            "mode": "multiple", "status": "different", "combinations": 16,
            "differences": 9, "state_changes": 9, "full_credit_changes": 3,
            "other_score_changes": 6,
            "examples": {
                "other_score_changes": {
                    "selected": ["A", "C"],
                    "canvas": {"score": 0.0, "state": "wrong"},
                    "moodle": {"score": 0.5, "state": "partial"},
                },
                "full_credit_changes": {
                    "selected": ["A", "B", "C"],
                    "canvas": {"score": 0.5, "state": "partial"},
                    "moodle": {"score": 1.0, "state": "full"},
                },
            },
        })
