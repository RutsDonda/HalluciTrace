import pytest

from codecheck.finding import CheckResult, Finding


def make(**changes: object) -> Finding:
    fields: dict[str, object] = {
        "file": "app/report.py",
        "line": 9,
        "end_line": 9,
        "check": "functions",
        "rule": "unknown-function",
        "severity": "warning",
        "message": "DataFrame has no method 'sort'",
        "proof": "pandas 3.1.2: no 'sort' on pandas.core.frame.DataFrame",
        "suggestion": "sort_values",
    }
    fields.update(changes)
    return Finding(**fields)  # type: ignore[arg-type]


def test_valid_finding_keeps_its_fields() -> None:
    f = make()
    assert (f.file, f.line, f.end_line, f.severity) == ("app/report.py", 9, 9, "warning")
    assert f.suggestion == "sort_values"


def test_suggestion_is_optional() -> None:
    f = Finding("a.py", 1, 1, "packages", "unknown-package", "error", "msg", "proof")
    assert f.suggestion is None


def test_finding_is_frozen() -> None:
    with pytest.raises(AttributeError):
        make().line = 3  # type: ignore[misc]


@pytest.mark.parametrize("proof", ["", "   "])
def test_empty_proof_is_rejected(proof: str) -> None:
    with pytest.raises(ValueError, match="proof"):
        make(proof=proof)


@pytest.mark.parametrize(("line", "end_line"), [(0, 1), (-1, 1), (5, 4), (1, 0)])
def test_invalid_lines_are_rejected(line: int, end_line: int) -> None:
    with pytest.raises(ValueError, match="line"):
        make(line=line, end_line=end_line)


@pytest.mark.parametrize(("line", "end_line"), [("9", 9), (9, 9.0), (True, 1)])
def test_non_integer_lines_are_rejected(line: object, end_line: object) -> None:
    with pytest.raises(ValueError, match="line"):
        make(line=line, end_line=end_line)


def test_multi_line_span_is_allowed() -> None:
    assert make(line=3, end_line=7).end_line == 7


@pytest.mark.parametrize("severity", ["info", "Error", ""])
def test_unknown_severity_is_rejected(severity: str) -> None:
    with pytest.raises(ValueError, match="severity"):
        make(severity=severity)


@pytest.mark.parametrize(
    "file",
    [
        "",
        "/app/report.py",
        "C:/app/report.py",
        "C:\\app\\report.py",
        "\\\\server\\share\\report.py",
        "../report.py",
        "app/../../report.py",
        "app\\..\\report.py",
    ],
)
def test_file_must_be_relative_without_dot_dot(file: str) -> None:
    with pytest.raises(ValueError, match="file"):
        make(file=file)


@pytest.mark.parametrize(
    ("given", "stored"),
    [("app\\report.py", "app/report.py"), ("app\\sub/report.py", "app/sub/report.py")],
)
def test_backslashes_become_forward_slashes(given: str, stored: str) -> None:
    assert make(file=given).file == stored


def test_dots_inside_a_name_are_allowed() -> None:
    assert make(file="app/v1..2.py").file == "app/v1..2.py"


def test_to_dict_has_every_field() -> None:
    assert make().to_dict() == {
        "file": "app/report.py",
        "line": 9,
        "end_line": 9,
        "check": "functions",
        "rule": "unknown-function",
        "severity": "warning",
        "message": "DataFrame has no method 'sort'",
        "proof": "pandas 3.1.2: no 'sort' on pandas.core.frame.DataFrame",
        "suggestion": "sort_values",
        "subject": None,
    }


def test_subject_names_what_the_finding_is_about() -> None:
    assert make().subject is None
    assert make(subject="sort").subject == "sort"


@pytest.mark.parametrize("suggestion", ["sort_values", None])
def test_dict_round_trip(suggestion: str | None) -> None:
    f = make(suggestion=suggestion)
    assert Finding.from_dict(f.to_dict()) == f


def test_dict_round_trip_after_backslash_conversion() -> None:
    f = make(file="app\\report.py")
    assert Finding.from_dict(f.to_dict()) == f


def test_from_dict_without_suggestion() -> None:
    data = make().to_dict()
    del data["suggestion"]
    assert Finding.from_dict(data).suggestion is None


def test_from_dict_without_subject() -> None:
    data = make(subject="sort").to_dict()
    del data["subject"]
    assert Finding.from_dict(data).subject is None


def test_from_dict_reports_missing_fields() -> None:
    data = make().to_dict()
    del data["proof"]
    with pytest.raises(ValueError, match="missing.*proof"):
        Finding.from_dict(data)


def test_from_dict_reports_unknown_fields() -> None:
    data = {**make().to_dict(), "colour": "red"}
    with pytest.raises(ValueError, match="unknown.*colour"):
        Finding.from_dict(data)


def test_from_dict_still_validates() -> None:
    with pytest.raises(ValueError, match="proof"):
        Finding.from_dict({**make().to_dict(), "proof": ""})


def test_check_result_defaults_are_empty() -> None:
    r = CheckResult()
    assert (r.findings, r.unknowns, r.failure) == ((), (), None)


def test_check_result_holds_findings_unknowns_and_failure() -> None:
    f = make()
    r = CheckResult(findings=(f,), unknowns=("cannot infer type of df",), failure=None)
    assert r.findings == (f,)
    assert r.unknowns == ("cannot infer type of df",)


def test_check_result_failure_needs_a_reason() -> None:
    assert CheckResult(failure="pyright not installed").failure == "pyright not installed"
    with pytest.raises(ValueError, match="failure"):
        CheckResult(failure="  ")
