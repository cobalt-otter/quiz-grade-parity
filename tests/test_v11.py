"""Tests for summary JSON fields, Markdown report export and --version."""
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "quiz_grade_parity", *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )


def test_summary_counts_for_same_different_unsupported_and_error():
    cases = [
        ("moodle-same.xml", 0, {"same": 3}),
        ("moodle-changed.xml", 1, None),
    ]
    for moodle, code, _ in cases:
        run = run_cli("examples/canvas.xml", f"examples/{moodle}", "--json")
        assert run.returncode == code, run.stderr
        data = json.loads(run.stdout)
        s = data["summary"]
        assert s["total"] == len(data["questions"])
        assert s["same"] + s["different"] + s["unsupported"] == s["total"]
        assert s["errors"] == 0 and data["exit_code"] == code
        assert "questions" in data and "scope" in data

    uns = run_cli("examples/canvas-unsupported.xml", "examples/moodle-changed.xml", "--json")
    udata = json.loads(uns.stdout)
    assert uns.returncode == 2 and udata["summary"]["unsupported"] >= 1

    err = run_cli("examples/missing.xml", "examples/moodle-same.xml", "--json")
    edata = json.loads(err.stdout)
    assert err.returncode == 2 and edata["summary"]["errors"] == 1


def test_markdown_written_safely_alongside_unchanged_stdout(tmp_path):
    md = tmp_path / "report.md"
    plain = run_cli("examples/canvas.xml", "examples/moodle-changed.xml", "--json")
    marked = run_cli("examples/canvas.xml", "examples/moodle-changed.xml",
                     "--json", "--markdown", md)
    assert marked.returncode == plain.returncode == 1
    assert marked.stdout == plain.stdout
    text = md.read_text(encoding="utf-8")
    assert text.startswith("# Quiz Grade Parity")

    again = run_cli("examples/canvas.xml", "examples/moodle-changed.xml", "--markdown", md)
    assert again.returncode == 2
    assert again.stdout == ""
    assert md.read_text(encoding="utf-8") == text


def test_markdown_escapes_cells():
    from quiz_grade_parity.__main__ import render_markdown

    data = {
        "summary": {"total": 1, "same": 0, "different": 1, "unsupported": 0},
        "errors": [], "questions": [{
            "status": "different", "question": "Q|<script>", "mode": "single",
            "combinations": 2, "differences": 1, "examples": {
                "other": {"selected": ["a|b\n<script>"]}
            },
        }],
    }
    text = render_markdown(data)
    assert "<script>" not in text
    assert "\\|" in text


def test_version_flag_exits_zero():
    parser_run = run_cli("--version")
    assert parser_run.returncode == 0
    assert "1.3.0" in parser_run.stdout
    from quiz_grade_parity import VERSION
    assert VERSION == "1.3.0"
