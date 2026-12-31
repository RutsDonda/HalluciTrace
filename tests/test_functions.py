import sys
from importlib.metadata import version
from pathlib import Path

import jedi
import pytest

from codecheck.changed import analyse
from codecheck.finding import CheckResult, Finding
from codecheck.functions import check_calls

# The Python running the tests, which has pandas and requests installed as dev dependencies.
PYTHON = Path(sys.executable)
PRELUDE = """\
import json
import os

import pandas as pd
import requests

df = pd.DataFrame()
"""
PANDAS = f"pandas {version('pandas')}"
REQUESTS = f"requests {version('requests')}"
STDLIB = "Python {}.{}.{} standard library".format(*sys.version_info[:3])


def check(repo: Path, code: str, python: Path = PYTHON) -> CheckResult:
    """Check the calls in `code`, written after PRELUDE. Only the lines of `code` are changed."""
    source = PRELUDE + code
    first = PRELUDE.count("\n") + 1
    changed = set(range(first, source.count("\n") + 2))
    return check_calls("m.py", source, analyse(source, changed).calls, repo, python)


def only(result: CheckResult) -> Finding:
    assert result.failure is None
    assert len(result.findings) == 1, result
    return result.findings[0]


@pytest.mark.parametrize(
    ("code", "rule", "severity", "proof", "suggestion"),
    [
        (
            'df.sort(by="age")',
            "unknown-function",
            "warning",
            [PANDAS, "pandas.core.frame.DataFrame", "pandas.core.generic.NDFrame.__getattr__"],
            "insert",  # difflib scores "insert" 0.6 and "sort_values" only 0.53
        ),
        (
            'df.sort_values(by="age", order="asc")',
            "unknown-argument",
            "error",
            [PANDAS, "pandas.core.frame.DataFrame.sort_values", "sort_values(by: IndexLabel"],
            None,
        ),
        (
            'requests.fetch("u")',
            "unknown-function",
            "error",
            [REQUESTS, "module requests"],
            "patch",
        ),
        (
            'requests.get("u", retries=3)',
            "unknown-argument",
            "error",
            [REQUESTS, "requests.api.get", "get(url", "timeout"],
            None,
        ),
        ('json.parse("x")', "unknown-function", "error", [STDLIB, "module json"], None),
        ('os.makedir("a")', "unknown-function", "error", [STDLIB, "module os"], "makedirs"),
        (
            'requests.Session().get_json("u")',
            "unknown-function",
            "error",
            [REQUESTS, "requests.sessions.Session instance"],
            None,
        ),
    ],
)
def test_reports(
    tmp_path: Path, code: str, rule: str, severity: str, proof: list[str], suggestion: str | None
) -> None:
    finding = only(check(tmp_path, code))
    assert (finding.file, finding.line, finding.check) == ("m.py", 8, "functions")
    assert (finding.rule, finding.severity, finding.suggestion) == (rule, severity, suggestion)
    for part in proof:
        assert part in finding.proof


@pytest.mark.parametrize(
    "code",
    [
        'df.sort_values(by="age")',
        'requests.get("u", timeout=3)',
        "df.age.mean()",
        "json.dumps({}, pretty=True)",
        'def f(x):\n    return x.sort_by("a")',
    ],
)
def test_does_not_report(tmp_path: Path, code: str) -> None:
    result = check(tmp_path, code)
    assert result.failure is None
    assert result.findings == ()


def test_unknown_object_is_recorded_as_unknown(tmp_path: Path) -> None:
    result = check(tmp_path, 'def f(x):\n    return x.sort_by("a")')
    assert len(result.unknowns) == 1
    assert result.unknowns[0].startswith("m.py:9: ")
    assert "'sort_by'" in result.unknowns[0]


def test_findings_name_the_function_or_argument(tmp_path: Path) -> None:
    assert only(check(tmp_path, 'os.makedir("a")')).subject == "makedir"
    assert only(check(tmp_path, 'requests.get("u", retries=3)')).subject == "retries"


def test_unknown_argument_names_the_closest_parameter(tmp_path: Path) -> None:
    finding = only(check(tmp_path, 'requests.get("u", timout=3)'))
    assert (finding.rule, finding.suggestion) == ("unknown-argument", "timeout")


def test_each_unknown_keyword_is_reported(tmp_path: Path) -> None:
    result = check(tmp_path, 'requests.get("u", retries=3, backoff=1, timeout=3)')
    assert [f.message for f in result.findings] == [
        "requests.api.get() has no keyword argument 'retries'.",
        "requests.api.get() has no keyword argument 'backoff'.",
    ]


def test_dictionary_unpacking_checks_only_named_arguments(tmp_path: Path) -> None:
    assert check(tmp_path, 'requests.get("u", **{"retries": 3})').findings == ()
    finding = only(check(tmp_path, 'requests.get("u", retries=3, **{"timeout": 3})'))
    assert finding.message == "requests.api.get() has no keyword argument 'retries'."


def test_function_in_the_repository(tmp_path: Path) -> None:
    code = "def greet(name, **extra):\n    pass\ndef shout(name):\n    pass\n"
    code += 'greet(name="a", loud=True)\nshout(name="a", loud=True)'
    finding = only(check(tmp_path, code))
    assert (finding.line, finding.rule) == (13, "unknown-argument")
    assert "this repository" in finding.proof
    assert "shout(name)" in finding.proof


def test_module_with_getattr_gives_a_warning(tmp_path: Path) -> None:
    (tmp_path / "lazy.py").write_text("def __getattr__(name):\n    pass\n", encoding="utf-8")
    finding = only(check(tmp_path, "import lazy\nlazy.thing()"))
    assert (finding.rule, finding.severity) == ("unknown-function", "warning")
    assert "lazy.__getattr__" in finding.proof


def test_unknown_plain_name_is_not_a_bug(tmp_path: Path) -> None:
    result = check(tmp_path, "undefined_function(1)")
    assert result.findings == ()
    assert len(result.unknowns) == 1


def test_jedi_error_makes_that_call_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_goto = jedi.Script.goto

    def goto(self: jedi.Script, line: int, column: int, **kwargs: bool) -> list[object]:
        if line == 8:
            raise RuntimeError("jedi broke")
        return real_goto(self, line, column, **kwargs)

    monkeypatch.setattr(jedi.Script, "goto", goto)
    result = check(tmp_path, 'json.parse("x")\nos.makedir("a")')
    assert [f.line for f in result.findings] == [9]
    assert result.unknowns == ("m.py:8: Jedi failed on 'parse': RuntimeError('jedi broke')",)


def test_missing_environment_is_a_failure(tmp_path: Path) -> None:
    result = check(tmp_path / "repo", 'json.parse("x")', python=tmp_path / "missing" / "python")
    assert result.findings == ()
    assert result.failure is not None
