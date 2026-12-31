import subprocess
import sys
from pathlib import Path

import pytest

from eval.planted import case_path, codecheck_source, judge, run_cases, summarise, write_repo

FAKE = {
    "id": "fake-fn-01",
    "kind": "function",
    "code": "import json\n\ndata = json.parse('{}')\nprint(data)\n",
    "line": 3,
    "expected": "unknown-function",
}
REAL = {
    "id": "real-fn-01",
    "kind": "function",
    "code": "import json\n\ndata = json.loads('{}')\nprint(data)\n",
    "line": 3,
    "expected": None,
}


def finding(file: str, line: int, rule: str, proof: str = "proof") -> dict[str, object]:
    return {
        "file": file,
        "line": line,
        "end_line": line,
        "rule": rule,
        "severity": "error",
        "message": "m",
        "proof": proof,
    }


def test_case_path() -> None:
    assert case_path(FAKE) == "cases/fake_fn_01.py"
    assert case_path({**FAKE, "path": "shop/cart.py"}) == "shop/cart.py"


def test_fake_is_caught_only_by_the_expected_rule_on_its_line() -> None:
    path = case_path(FAKE)
    caught = {"findings": [finding(path, 3, "unknown-function")], "unknowns": []}
    assert judge(FAKE, caught)["status"] == "caught"
    for wrong in (finding(path, 4, "unknown-function"), finding(path, 3, "reportCallIssue")):
        assert judge(FAKE, {"findings": [wrong], "unknowns": []})["status"] == "missed"


def test_expected_rule_in_a_joined_proof_counts() -> None:
    joined = finding(
        case_path(FAKE),
        3,
        "reportAttributeAccessIssue",
        "pyright/reportAttributeAccessIssue: x\nfunctions/unknown-function: y",
    )
    assert judge(FAKE, {"findings": [joined], "unknowns": []})["status"] == "caught"


def test_any_finding_in_a_real_case_is_a_false_alarm() -> None:
    other_line = finding(case_path(REAL), 1, "F401")
    judged = judge(REAL, {"findings": [other_line], "unknowns": []})
    assert judged["status"] == "false alarm"
    assert judged["findings"] == ["cases/real_fn_01.py:1 error F401: m"]
    assert judge(REAL, {"findings": [], "unknowns": []})["status"] == "clean"


def test_unknowns_are_matched_by_file_and_line() -> None:
    unknowns = ["functions: cases/real_fn_01.py:3: cannot check 'loads'", "x: other.py:3: y"]
    assert judge(REAL, {"findings": [], "unknowns": unknowns})["unknowns"] == [unknowns[0]]


def test_summary_counts_by_kind() -> None:
    judged = [
        {
            "id": "a",
            "kind": "package",
            "expected": "unknown-package",
            "status": "caught",
            "unknowns": [],
        },
        {
            "id": "b",
            "kind": "function",
            "expected": "unknown-function",
            "status": "missed",
            "unknowns": ["u"],
        },
        {"id": "c", "kind": "function", "expected": None, "status": "false alarm", "unknowns": []},
    ]
    summary = summarise([{}, {}, {}], judged)
    assert summary["caught"] == {"count": 1, "of": 2}
    assert summary["caught_by_kind"]["function"] == {"count": 0, "of": 1}
    assert summary["false_alarms"] == {"count": 1, "of": 1}
    assert summary["unknown"] == ["b"]
    assert summary["wrong"] == ["b", "c"]


def test_write_repo_puts_each_case_in_an_untracked_file(tmp_path: Path) -> None:
    case = {**REAL, "files": {"pkg/helpers.py": "X = 1\n"}}
    write_repo(tmp_path, [case])
    assert (tmp_path / "cases" / "real_fn_01.py").read_text(encoding="utf-8") == REAL["code"]
    assert (tmp_path / "pkg" / "helpers.py").is_file()
    untracked = subprocess.run(
        ["git", "-C", str(tmp_path), "status", "--porcelain", "-uall"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "?? cases/real_fn_01.py" in untracked


def test_cases_run_through_codecheck_offline() -> None:
    (report,) = run_cases([FAKE, REAL], Path(sys.executable), batch=25, offline=True)
    assert report["failures"] == {}
    assert judge(FAKE, report)["status"] == "caught"
    assert judge(REAL, report)["status"] == "clean"


def test_codecheck_source_accepts_this_checkout() -> None:
    checkout = Path(__file__).resolve().parents[1]
    assert codecheck_source(checkout) == checkout / "src" / "codecheck"


def test_codecheck_source_stops_for_another_checkout(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="codecheck is imported from"):
        codecheck_source(tmp_path)
