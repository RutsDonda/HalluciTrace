import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from codecheck.cli import clean, exit_code, main, no_network, render, run_checks
from codecheck.finding import CheckResult, Finding, Severity
from codecheck.packages import PyPI, TopPackages

INVENTED = "notarealpkg_codecheck_e2e"
APP = f"""\
import json
import sqlite3

import {INVENTED}


def lookup(conn: sqlite3.Connection, name: str) -> None:
    json.parse(name)
    conn.execute("SELECT * FROM users WHERE name = '" + name + "'")
    {INVENTED}.run()
"""


def finding(severity: Severity = "error", **changes: object) -> Finding:
    fields: dict[str, object] = {
        "file": "app.py",
        "line": 8,
        "end_line": 8,
        "check": "functions",
        "rule": "unknown-function",
        "severity": severity,
        "message": "module json has no attribute 'parse'.",
        "proof": "functions/unknown-function: Python standard library\npyright/x: not known",
        "suggestion": None,
    }
    fields.update(changes)
    return Finding(**fields)  # type: ignore[arg-type]


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "README.md").write_text("demo\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    return root


def fake_pypi(tmp_path: Path) -> PyPI:
    """PyPI that says 404 for the invented package and fails the test for anything else."""
    missing = f"https://pypi.org/pypi/{INVENTED.replace('_', '-')}/json"

    def fetch(url: str) -> tuple[int, bytes]:
        assert url == missing, f"unexpected request to {url}"
        return 404, b""

    now = datetime(2026, 12, 31, tzinfo=UTC)
    top = TopPackages(frozenset(), "2026-12-01")
    return PyPI(cache=tmp_path / "cache", top=top, fetch=fetch, now=lambda: now)


def test_clean_removes_terminal_control_characters() -> None:
    assert clean("ok\x1b[2J\x07 \u202eevil\u202c\r\x9bend\x7f") == "ok[2J evilend"
    assert clean("two\nlines\tand tab") == "two\nlines\tand tab"


def test_render_cleans_text_from_the_repository() -> None:
    bad = finding(file="a\x1b[31m.py", message="name 'x\x1b]0;title\x07' is unknown")
    text = render([bad], {"functions": CheckResult((bad,))}, 1.0, [])
    assert "\x1b" not in text and "\x07" not in text
    assert "a[31m.py:8: error" in text


def test_render_shows_each_finding_and_a_summary() -> None:
    error = finding(suggestion="loads")
    warning = finding("warning", line=9, end_line=9, rule="F841", check="ruff", proof="ruff said")
    results = {
        "functions": CheckResult((error,), unknowns=("app.py:10: cannot check 'run'",)),
        "pyright": CheckResult(failure="pyright took longer than 60 seconds"),
    }
    text = render([error, warning], results, 2.345, ["Note text."])
    assert text.splitlines() == [
        "Note: Note text.",
        "",
        "app.py:8: error: unknown-function (functions)",
        "    module json has no attribute 'parse'.",
        "    proof: functions/unknown-function: Python standard library",
        "           pyright/x: not known",
        "    suggestion: loads",
        "",
        "app.py:9: warning: F841 (ruff)",
        "    module json has no attribute 'parse'.",
        "    proof: ruff said",
        "",
        "Check failed: pyright: pyright took longer than 60 seconds",
        "",
        "Findings: 2 (1 error, 1 warning). Could not be checked: 1. Checks failed: 1. Time: 2.3 s.",
    ]


def test_render_without_findings_never_says_the_code_is_correct() -> None:
    text = render([], {"ruff": CheckResult()}, 0.5, [])
    assert "No problems found by these checks." in text
    assert "correct" not in text.lower()


@pytest.mark.parametrize(
    ("severities", "failed", "code"),
    [
        ([], False, 0),
        (["warning"], False, 0),
        (["warning", "error"], False, 1),
        ([], True, 2),
        (["warning"], True, 2),
        (["error"], True, 1),  # errors win over a failed check
    ],
)
def test_exit_code(severities: list[Severity], failed: bool, code: int) -> None:
    findings = [finding(s) for s in severities]
    results = {"ruff": CheckResult(failure="ruff is not installed" if failed else None)}
    assert exit_code(findings, results) == code


def test_a_crashing_check_fails_and_the_others_continue() -> None:
    def crash() -> CheckResult:
        raise RuntimeError("boom")

    results = run_checks({"ruff": crash, "semgrep": lambda: CheckResult(unknowns=("u",))})
    assert results["ruff"].failure == "crashed: RuntimeError('boom')"
    assert results["semgrep"] == CheckResult(unknowns=("u",))


def test_a_python_inside_the_repository_is_never_started(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A repository could ship a fake .venv that runs anything. These files are not real
    # programs, so starting one would make a check fail; codecheck must not even try.
    for fake in (".venv/Scripts/python.exe", ".venv/bin/python", "venv/bin/python"):
        (repo / fake).parent.mkdir(parents=True, exist_ok=True)
        (repo / fake).write_text("not a program\n", encoding="utf-8")
    (repo / "ok.py").write_text("import json\n\njson.parse('{}')\n", encoding="utf-8")
    code = main(["diff", "--repo", str(repo), "--offline", "--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["failures"] == {}
    assert "function checks are limited" in report["notes"][0]
    assert "--python" in report["notes"][0]
    assert [f["rule"] for f in report["findings"]] == ["unknown-function"]  # json is stdlib
    assert code == 1


def test_offline_never_asks_pypi() -> None:
    with pytest.raises(OSError, match="offline"):
        no_network("https://pypi.org/pypi/requests/json")


def test_bad_input_exits_with_2(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["diff", "--repo", str(tmp_path / "missing")]) == 2
    assert main(["diff", "--repo", str(tmp_path)]) == 2  # not a Git repository
    assert main(["diff", "--repo", str(repo), "--base", "no-such-commit"]) == 2
    assert main(["diff", "--repo", str(repo), "--python", str(tmp_path / "python")]) == 2
    errors = capsys.readouterr().err
    assert "codecheck: error:" in errors


def test_end_to_end_reports_package_function_and_sql(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "app.py").write_text(APP, encoding="utf-8")
    argv = ["diff", "--repo", str(repo), "--python", sys.executable, "--json"]
    code = main(argv, pypi=fake_pypi(tmp_path))
    report = json.loads(capsys.readouterr().out)
    found = [(f["line"], f["check"], f["rule"], f["severity"]) for f in report["findings"]]
    # Errors come first. The import name is not a known PyPI name, so a 404 only warns.
    assert found == [
        (8, "functions", "unknown-function", "error"),
        (9, "semgrep", "sql-built-from-strings", "error"),
        (4, "packages", "unknown-package", "warning"),
    ]
    # Pyright also saw json.parse; its proof was joined into the same finding.
    assert "pyright/" in report["findings"][0]["proof"]
    assert report["failures"] == {}
    # Jedi cannot know a module that does not exist, so its .run() call is unknown, not a bug.
    assert "functions: app.py:10: cannot check 'run'" in "\n".join(report["unknowns"])
    assert code == 1


def test_end_to_end_path_methods_are_not_false_alarms(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Jedi reads Path / str, .parent and .with_suffix() as PurePath, which has no file methods.
    code = (
        "from pathlib import Path\n\n"
        '(Path("build") / "out.txt").write_text("done")\n'
        'Path("a/b").parent.mkdir(parents=True, exist_ok=True)\n'
        'print(Path("x").with_suffix(".txt").read_text())\n'
    )
    (repo / "paths.py").write_text(code, encoding="utf-8")
    argv = ["diff", "--repo", str(repo), "--python", sys.executable, "--offline", "--json"]
    code_returned = main(argv)
    report = json.loads(capsys.readouterr().out)
    assert report["findings"] == []
    assert len([u for u in report["unknowns"] if "Not reported: Pyright" in u]) == 3
    assert code_returned == 0


def test_end_to_end_clean_change_without_project_python(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "ok.py").write_text("import json\n\nprint(json.dumps({}))\n", encoding="utf-8")
    code = main(["diff", "--repo", str(repo), "--offline"])
    text = capsys.readouterr().out
    assert "function checks are limited" in text
    assert "No problems found by these checks." in text
    assert code == 0
