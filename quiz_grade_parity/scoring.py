"""Compare exact scores in order of selection size and then option text."""
from fractions import Fraction
from itertools import combinations
from math import lcm

EPS = Fraction(1, 1_000_000)
LIMIT = 12


def _grade_sum(score, multiple, unit, tolerance):
    """Clamp the final sum only for multiple answers, then classify it."""
    if multiple:
        if score < 0:
            score = 0
        elif score > unit:
            score = unit
    state = "wrong" if score < tolerance else "full" if score > unit - tolerance else "partial"
    return score, state


def grade(item, selected):
    score = sum((item.weights[text] for text in selected), Fraction(0))
    score, state = _grade_sum(score, item.mode == "multiple", 1, EPS)
    return Fraction(score), state


def _scaled_options(a, b):
    """Give both keys and EPS a common denominator before enumerating subsets."""
    scale = EPS.denominator
    for item in (a, b):
        for weight in item.weights.values():
            scale = lcm(scale, weight.denominator)
    # Every scaled weight is integral, so these conversions lose no precision.
    options = [(text, int(a.weights[text] * scale), int(b.weights[text] * scale))
               for text in sorted(a.weights)]
    return scale, options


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
    multiple = a.mode == "multiple"
    if multiple and len(a.weights) > LIMIT:
        return dict(row, issues=[f"more than {LIMIT} multiple-answer options"])
    row.update(status="same", differences=0, full_credit_changes=0, other_score_changes=0,
               state_changes=0, examples={})
    # Identical per-option fractions give identical sums for every selection.
    # Even tiny differences still need enumeration because they can accumulate.
    if a.weights == b.weights:
        row["combinations"] = 2 ** len(a.weights) if multiple else len(a.weights)
        return row
    scale, options = _scaled_options(a, b)
    tolerance = int(EPS * scale)
    sizes = range(len(options) + 1) if multiple else [1]
    for size in sizes:
        for selected in combinations(options, size):
            row["combinations"] += 1
            x = y = 0
            for _, dx, dy in selected:
                x += dx
                y += dy
            if x == y:
                continue
            x, xs = _grade_sum(x, multiple, scale, tolerance)
            y, ys = _grade_sum(y, multiple, scale, tolerance)
            if xs == ys and abs(x - y) <= tolerance:
                continue
            kind = "full_credit_changes" if (xs == "full") != (ys == "full") else "other_score_changes"
            row["status"] = "different"
            row["differences"] += 1
            row[kind] += 1
            row["state_changes"] += int(xs != ys)
            if kind not in row["examples"]:
                row["examples"][kind] = dict(selected=[text for text, _, _ in selected],
                                             canvas=dict(score=x / scale, state=xs),
                                             moodle=dict(score=y / scale, state=ys))
    return row
