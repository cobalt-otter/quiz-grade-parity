"""Exhaustive one-response comparison, with a deterministic first witness."""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .inputs import Unsupported, read
from .scoring import EPS, LIMIT, compare, grade

SCOPE = ("Canvas Classic Quizzes only (user-confirmed origin) vs Moodle multichoice. "
         "Normalized single attempt. Empty multiple response modeled as zero.")
PROGRAM = "python3 -m quiz_grade_parity"
EXAMPLE = PROGRAM + " examples/canvas.xml examples/moodle-changed.xml"


def report(args):
    groups = defaultdict(lambda: ([], []))
    errors = []
    for i, (side, path, hint) in enumerate((
        ("canvas", args.canvas, "First file: use the Canvas Classic assessment XML export."),
        ("moodle", args.moodle, "Second file: use the Moodle XML bank exported after import."),
    )):
        try:
            for item in read(path, side):
                groups[item.stem or item.label + "\x00"][i].append(item)
        except (OSError, ParseError, UnicodeError, Unsupported) as error:
            detail = error.strerror if isinstance(error, OSError) else str(error)
            errors.append(f"{side} {Path(path).name!r}: {detail}. {hint}")
    # An unreadable file gives no evidence about which questions are missing.
    rows = [] if errors else [compare(stem.rstrip("\x00"), *pair) for stem, pair in groups.items()]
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
    parser = argparse.ArgumentParser(
        prog=PROGRAM, description=SCOPE, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("Try this from the repository root (expect exit 1)\n"
                f"  {EXAMPLE}\n\n"
                "0  All compared grades agree.\n"
                "1  Grading differs.\n"
                "2  Review unsupported questions or file errors."),
    )
    parser.add_argument("canvas", help="unpacked Classic assessment XML")
    parser.add_argument("moodle", help="Moodle question bank XML re-export")
    parser.add_argument("--json", action="store_true", help="write a JSON report")
    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        return 2
    args = parser.parse_args()
    data = report(args)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        render(data)
    return data["exit_code"]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
