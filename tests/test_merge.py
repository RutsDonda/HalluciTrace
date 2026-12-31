from dataclasses import replace

from codecheck.finding import CheckResult, Finding, Severity
from codecheck.merge import confirm_with_pyright, merge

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


def test_functions_error_is_kept_when_pyright_reports_the_same_name() -> None:
    ours = make("functions", "unknown-function", 4, "fetch")
    theirs = make("pyright", "reportAttributeAccessIssue", 4, "fetch")
    result = confirm_with_pyright(CheckResult((ours,)), CheckResult((theirs,)))
    assert result == CheckResult((ours,))


def test_functions_error_without_pyright_agreement_becomes_unknown() -> None:
    # Jedi reads Path("a") / "b" as a PurePath, which has no write_text; Pyright knows better.
    ours = make("functions", "unknown-function", 4, "write_text")
    other_name = make("pyright", "reportCallIssue", 4, "encoding")
    other_line = make("pyright", "reportAttributeAccessIssue", 5, "write_text")
    result = confirm_with_pyright(
        CheckResult((ours,), unknowns=("earlier",)), CheckResult((other_name, other_line))
    )
    assert result.findings == ()
    assert result.unknowns == (
        "earlier",
        (
            "app.py:4: functions says unknown-function about write_text"
            " Not reported: Pyright does not report 'write_text' on this line."
        ),
    )


def test_pyright_overload_error_naming_the_function_confirms_an_argument() -> None:
    # For a function with overloads, Pyright names the function, not the argument.
    ours = replace(
        make("functions", "unknown-argument", 4, "newline_mode"),
        message="builtins.open() has no keyword argument 'newline_mode'.",
    )
    theirs = make("pyright", "reportCallIssue", 4, "open")
    other_function = make("pyright", "reportCallIssue", 4, "print")
    assert confirm_with_pyright(CheckResult((ours,)), CheckResult((theirs,))).findings == (ours,)
    unconfirmed = confirm_with_pyright(CheckResult((ours,)), CheckResult((other_function,)))
    assert unconfirmed.findings == ()


def test_functions_error_is_unknown_when_pyright_failed() -> None:
    ours = make("functions", "unknown-argument", 4, "retries")
    result = confirm_with_pyright(CheckResult((ours,)), CheckResult(failure="pyright timed out"))
    assert result.findings == ()
    assert result.unknowns == (
        (
            "app.py:4: functions says unknown-argument about retries"
            " Not reported: Pyright did not run, so it could not confirm."
        ),
    )


def test_functions_warnings_do_not_need_pyright() -> None:
    warning = make("functions", "unknown-function", 4, "sort", severity="warning")
    assert confirm_with_pyright(CheckResult((warning,)), CheckResult()).findings == (warning,)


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
