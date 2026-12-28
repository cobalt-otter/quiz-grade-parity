"""Exhaustive one-response comparison, with a deterministic first witness."""
import argparse
from collections import Counter, defaultdict
import csv
import errno
from html import escape
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from . import VERSION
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
    by_status = Counter(r["status"] for r in rows)
    summary = {
        "total": len(rows),
        "same": by_status["same"],
        "different": by_status["different"],
        "unsupported": by_status["unsupported"],
        "total_combinations": sum(r.get("combinations") or 0 for r in rows),
        "total_differences": sum(r.get("differences") or 0 for r in rows),
        "errors": len(errors),
    }
    return dict(scope=SCOPE, tolerance=float(EPS), errors=errors, questions=rows,
                summary=summary, exit_code=code)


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


def _md_cell(value):
    text = escape(str(value), quote=True)
    text = text.replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`")
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def render_markdown(data):
    lines = [
        "# Quiz Grade Parity", "",
        f"Questions: {data['summary']['total']} · same: {data['summary']['same']} · "
        f"different: {data['summary']['different']} · unsupported: {data['summary']['unsupported']}",
        "",
    ]
    if data["errors"]:
        lines.extend(["## Input errors", ""] + [f"- {_md_cell(e)}" for e in data["errors"]] + [""])
    lines.extend([
        "| Status | Question | Mode | Combinations | Differences | First example |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for row in data["questions"]:
        example = next(iter(row.get("examples", {}).values()), None)
        detail = ("selected=" + ", ".join(example["selected"])
                  if example else "; ".join(row.get("issues", [])[:1]))
        lines.append(f"| {_md_cell(row['status'])} | {_md_cell(row['question'])} "
                     f"| {_md_cell(row.get('mode', '—'))} | {row.get('combinations') or 0} "
                     f"| {row.get('differences') if row.get('differences') is not None else 0} "
                     f"| {_md_cell(detail)} |")
    return "\n".join(lines) + "\n"


def write_new(path, text):
    data = text.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    info = os.fstat(fd)
    complete = False
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        complete = True
    finally:
        if not complete:
            try:
                if os.path.samestat(info, os.stat(path, follow_symlinks=False)):
                    os.unlink(path)
            except OSError:
                pass



CSV_COLUMNS = (
    "question", "status", "mode", "combinations", "differences",
    "full_credit_changes", "other_score_changes", "state_changes", "issues",
)


def _csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value)
    probe = text.lstrip(" \t\r\n")
    if text[:1] in ("=", "+", "-", "@", "\t", "\r") or probe[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def render_items_csv(data):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for row in data["questions"]:
        writer.writerow([
            _csv_cell(row.get("question", "")),
            _csv_cell(row.get("status", "")),
            _csv_cell(row.get("mode", "")),
            _csv_cell(row.get("combinations")),
            _csv_cell(row.get("differences")),
            _csv_cell(row.get("full_credit_changes")),
            _csv_cell(row.get("other_score_changes")),
            _csv_cell(row.get("state_changes")),
            _csv_cell("; ".join(row.get("issues") or [])),
        ])
    return "\ufeff" + buffer.getvalue()


_XML_INVALID_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def _xml_text(value):
    cleaned = _XML_INVALID_RE.sub("\ufffd", str(value))
    return escape(cleaned, quote=True)


def render_junit(data):
    """Render a self-consistent JUnit testsuite from a report dict.

    same -> pass, different -> failure, unsupported -> skipped.
    File-level input errors go to <system-err> with errors="0" (exit code stays 2).
    """
    rows = data.get("questions") or []
    failures = sum(1 for row in rows if row.get("status") == "different")
    skipped = sum(1 for row in rows if row.get("status") == "unsupported")
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f'<testsuite name="quiz-grade-parity" tests="{len(rows)}" '
        f'failures="{failures}" skipped="{skipped}" errors="0">',
    ]
    for row in rows:
        status = row.get("status", "unsupported")
        attrs = (f'classname="quiz-grade-parity" '
                 f'name="{_xml_text(row.get("question", ""))}"')
        if status == "same":
            lines.append(f"  <testcase {attrs} />")
        elif status == "different":
            detail = (f'{row.get("differences") or 0} of '
                      f'{row.get("combinations") or 0} combinations differ')
            issues = "; ".join(str(i) for i in (row.get("issues") or []))
            body = detail + (f"; {issues}" if issues else "")
            lines.extend([
                f"  <testcase {attrs}>",
                f'    <failure message="{_xml_text(detail)}">{_xml_text(body)}</failure>',
                "  </testcase>",
            ])
        else:
            reason = ("; ".join(str(i) for i in (row.get("issues") or []))
                      or "unsupported question")
            lines.extend([
                f"  <testcase {attrs}>",
                f'    <skipped message="{_xml_text(reason)}" />',
                "  </testcase>",
            ])
    if data.get("errors"):
        joined = "\n".join(str(e) for e in data["errors"])
        lines.append(f"  <system-err>{_xml_text(joined)}</system-err>")
    lines.append("</testsuite>")
    return "\n".join(lines) + "\n"


def _non_negative_int(text):
    try:
        value = int(text, 10)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a non-negative integer") from None
    if value < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return value


def write_many_new(targets):
    """Publish (label, path, text) triples exclusively and atomically, or none."""
    abs_paths = [os.path.abspath(path) for _, path, _ in targets]
    if len(set(abs_paths)) != len(abs_paths):
        raise FileExistsError(errno.EEXIST, "duplicate output target", targets[0][1])
    for _, path, _ in targets:
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
    staged = []
    published = []
    try:
        for _, path, text in targets:
            parent = os.path.dirname(os.path.abspath(path))
            fd, tmp = tempfile.mkstemp(prefix=".quiz-grade-parity-", dir=parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(text.encode("utf-8"))
                    stream.flush()
                    os.fsync(stream.fileno())
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            info = os.stat(tmp, follow_symlinks=False)
            staged.append((tmp, info))
            os.link(tmp, path)
            published.append((path, info))
    except BaseException:
        for path, info in reversed(published):
            try:
                if os.path.samestat(info, os.stat(path, follow_symlinks=False)):
                    os.unlink(path)
            except OSError:
                pass
        raise
    finally:
        for tmp, info in staged:
            try:
                if os.path.samestat(info, os.stat(tmp, follow_symlinks=False)):
                    os.unlink(tmp)
            except OSError:
                pass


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
    parser.add_argument("--markdown", metavar="NEW.md",
                        help="also write a new Markdown report (never overwrites)")
    parser.add_argument("--items-csv", metavar="NEW.csv",
                        help="also write a new question-level CSV report (UTF-8 BOM, never overwrites)")
    parser.add_argument("--junit", metavar="NEW.xml",
                        help="also write a new JUnit XML report (never overwrites)")
    parser.add_argument("--summary-only", action="store_true",
                        help="print only the JSON summary object to stdout (files keep full report)")
    parser.add_argument("--max-diff", type=_non_negative_int, metavar="N", default=None,
                        help="exit 0 when total_differences <= N (otherwise 1; exit 2 errors still win)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        return 2
    args = parser.parse_args()
    if args.items_csv and not args.items_csv.endswith(".csv"):
        print("ERROR --items-csv requires a filename ending in .csv.", file=sys.stderr)
        return 2
    if args.junit and not args.junit.endswith(".xml"):
        print("ERROR --junit requires a filename ending in .xml.", file=sys.stderr)
        return 2
    data = report(args)
    if args.max_diff is not None and data["exit_code"] != 2:
        data["exit_code"] = int(data["summary"]["total_differences"] > args.max_diff)
    targets = []
    if args.markdown:
        targets.append(("Markdown report", args.markdown, render_markdown(data)))
    if args.items_csv:
        targets.append(("report", args.items_csv, render_items_csv(data)))
    if args.junit:
        targets.append(("JUnit report", args.junit, render_junit(data)))
    if targets:
        try:
            write_many_new(targets)
        except OSError as error:
            kind = "Markdown report" if args.markdown and not (args.items_csv or args.junit) else "report"
            print(f"ERROR cannot write {kind} ({error.strerror or 'I/O error'}).", file=sys.stderr)
            return 2
    if args.summary_only:
        print(json.dumps(data["summary"], ensure_ascii=False, indent=2))
    elif args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        render(data)
    return data["exit_code"]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
