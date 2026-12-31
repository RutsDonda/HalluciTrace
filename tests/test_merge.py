from codecheck.finding import CheckResult, Finding, Severity
from codecheck.merge import merge

CHANGED = {"app.py": frozenset({3, 4, 5, 9}), "b.py": frozenset({1})}


def make(
    check: str,
    rule: str,
    line: int,
    subject: str | None,
    severity: Severity = "error",
    file: str = "app.py",
    end_line: int | None = None,
    suggestion: str | None = None,
) -> Finding:
    return Finding(
        file,
        line,
        line if end_line is None else end_line,
        check,
        rule,
        severity,
        f"{check} says {rule} about {subject}",
        f"{check} proof",
        suggestion,
        subject,
    )


def test_keeps_only_findings_that_touch_a_changed_line() -> None:
    inside = make("ruff", "F821", 3, "x")
    spans_changed = make("pyright", "reportCallIssue", 6, "y", end_line=9)
    outside = make("ruff", "F841", 7, "z")
    other_file = make("ruff", "F821", 3, "x", file="c.py")
    result = merge([CheckResult((inside, spans_changed, outside, other_file))], CHANGED)
    assert result == (inside, spans_changed)


def test_joins_the_same_problem_from_two_checks() -> None:
    ours = make("functions", "unknown-function", 4, "fetch", suggestion="patch")
    theirs = make("pyright", "reportAttributeAccessIssue", 4, "fetch")
    (joined,) = merge([CheckResult((ours,)), CheckResult((theirs,))], CHANGED)
    assert (joined.check, joined.rule, joined.subject) == ("functions", "unknown-function", "fetch")
    assert joined.suggestion == "patch"
    assert joined.proof == (
        "functions/unknown-function: functions proof\n"
        "pyright/reportAttributeAccessIssue: pyright proof"
    )


def test_joined_problem_keeps_the_highest_severity() -> None:
    warning = make("functions", "unknown-function", 4, "sort", severity="warning")
    error = make("pyright", "reportAttributeAccessIssue", 4, "sort")
    (joined,) = merge([CheckResult((warning, error))], CHANGED)
    assert (joined.severity, joined.check) == ("error", "pyright")
    assert joined.proof.startswith("pyright/reportAttributeAccessIssue")
    assert "functions/unknown-function: functions proof" in joined.proof


def test_two_problems_on_one_line_stay_apart() -> None:
    retries = make("functions", "unknown-argument", 4, "retries")
    backoff = make("functions", "unknown-argument", 4, "backoff")
    sql = make("semgrep", "sql-built-from-strings", 4, None)
    unused = make("ruff", "F841", 4, None)
    assert merge([CheckResult((retries, backoff, sql, unused))], CHANGED) == (
        retries,
        backoff,
        sql,
        unused,
    )


def test_identical_findings_without_a_subject_are_joined() -> None:
    sql = make("semgrep", "sql-built-from-strings", 4, None)
    (joined,) = merge([CheckResult((sql,)), CheckResult((sql,))], CHANGED)
    assert joined == sql  # the same proof twice is kept once


def test_sorted_by_severity_then_file_then_line() -> None:
    findings = (
        make("ruff", "F841", 9, "a", severity="warning"),
        make("ruff", "F821", 9, "b"),
        make("ruff", "F821", 1, "c", file="b.py"),
        make("ruff", "F821", 3, "d"),
    )
    result = merge([CheckResult(findings)], CHANGED)
    assert [(f.severity, f.file, f.line) for f in result] == [
        ("error", "app.py", 3),
        ("error", "app.py", 9),
        ("error", "b.py", 1),
        ("warning", "app.py", 9),
    ]
