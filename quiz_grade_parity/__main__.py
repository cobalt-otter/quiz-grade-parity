"""Exhaustive one-response comparison, with a deterministic first witness."""
import argparse
import json
from collections import defaultdict
from fractions import Fraction
from itertools import combinations
from xml.etree.ElementTree import ParseError

from .inputs import Unsupported, read

EPS = Fraction(1, 1_000_000)
LIMIT = 12
SCOPE = ("Canvas Classic Quizzes only (user-confirmed origin) vs Moodle multichoice. "
         "Normalized single attempt. Empty multiple response modeled as zero.")


def grade(item, selected):
    score = sum((item.weights[text] for text in selected), Fraction(0))
    if item.mode == "multiple":
        score = max(Fraction(0), min(Fraction(1), score))
    state = "wrong" if score < EPS else "full" if score > 1 - EPS else "partial"
    return score, state


def compare(stem, left, right):
    row = dict(question=stem, canvas=[q.label for q in left], moodle=[q.label for q in right],
               status="unsupported", combinations=0, differences=None)
    issues = [f"{q.label}: {q.issue}" for q in left + right if q.issue]
    for name, group in (("canvas", left), ("moodle", right)):
        if not group:
            issues.append(f"missing {name} question")
        elif len(group) > 1:
            issues.append(f"ambiguous {name} question stem")
    if issues:
        return dict(row, issues=issues)
    a, b = left[0], right[0]
    if a.mode != b.mode:
        return dict(row, issues=[f"mode changed: Canvas {a.mode}, Moodle {b.mode}"])
    row["mode"] = a.mode
    if a.weights.keys() != b.weights.keys():
        return dict(row, issues=["different option texts"],
                    canvas_only=sorted(a.weights.keys() - b.weights.keys()),
                    moodle_only=sorted(b.weights.keys() - a.weights.keys()))
    options = sorted(a.weights)
    if a.mode == "multiple" and len(options) > LIMIT:
        return dict(row, issues=[f"more than {LIMIT} multiple-answer options"])
    row.update(status="same", differences=0, full_credit_changes=0, other_score_changes=0,
               state_changes=0, examples={})
    sizes = [1] if a.mode == "single" else range(len(options) + 1)
    for size in sizes:
        for selected in combinations(options, size):
            row["combinations"] += 1
            x, xs = grade(a, selected)
            y, ys = grade(b, selected)
            if xs == ys and abs(x - y) <= EPS:
                continue
            kind = "full_credit_changes" if (xs == "full") != (ys == "full") else "other_score_changes"
            row["status"] = "different"
            row["differences"] += 1
            row[kind] += 1
            row["state_changes"] += int(xs != ys)
            if kind not in row["examples"]:
                row["examples"][kind] = dict(selected=list(selected),
                                             canvas=dict(score=float(x), state=xs),
                                             moodle=dict(score=float(y), state=ys))
    return row


def report(args):
    groups = defaultdict(lambda: ([], []))
    errors = []
    for i, side in enumerate(("canvas", "moodle")):
        try:
            for item in read(getattr(args, side), side):
                groups[item.stem or item.label + "\x00"][i].append(item)
        except (OSError, ParseError, UnicodeError, Unsupported) as error:
            errors.append(f"{side}: {error}")
    rows = [compare(stem.rstrip("\x00"), *pair) for stem, pair in groups.items()]
    code = 2 if errors or any(r["status"] == "unsupported" for r in rows) else int(
        any(r["status"] == "different" for r in rows))
    return dict(scope=SCOPE, tolerance=float(EPS), errors=errors, questions=rows, exit_code=code)


def render(data):
    print(data["scope"])
    for error in data["errors"]:
        print("ERROR", error)
    for row in data["questions"]:
        print(f'[{row["status"]}] {row["question"]}')
        if row["status"] == "unsupported":
            print("  " + " | ".join(row["issues"]))
            for side in ("canvas_only", "moodle_only"):
                if row.get(side):
                    print(f"  {side}: {row[side]}")
            continue
        print("  {mode}: {differences}/{combinations} different, "
              "{full_credit_changes} full-credit changes, "
              "{other_score_changes} other score changes, {state_changes} grade-state changes".format(**row))
        for example in row["examples"].values():
            print("  {selected}: Canvas {canvas[score]:.12g} ({canvas[state]}), "
                  "Moodle {moodle[score]:.12g} ({moodle[state]})".format(**example))


def main():
    parser = argparse.ArgumentParser(description=SCOPE, epilog=
        "Exit 0: same. 1: different. 2: unsupported or invalid input takes precedence.")
    parser.add_argument("canvas", help="unpacked Classic assessment XML")
    parser.add_argument("moodle", help="Moodle question bank XML re-export")
    parser.add_argument("--json", action="store_true", help="write a JSON report")
    args = parser.parse_args()
    data = report(args)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        render(data)
    return data["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
