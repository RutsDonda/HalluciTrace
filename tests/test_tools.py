import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from codecheck import tools
from codecheck.finding import CheckResult
from codecheck.tools import RULES, Ran, pyright, ruff, run_command, semgrep

# Real output of each tool run on sample.py and broken.py in this folder (see sample.py).
SAVED = Path(__file__).parent / "fixtures" / "tools"
FILES = ["sample.py", "broken.py"]
PYTHON = Path("project") / "python"


class FakeRun:
    """Stands in for running a tool: gives back saved output and records each command."""

    def __init__(self, replies: dict[str, Ran | Exception]) -> None:
        self.replies = replies
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str], cwd: Path) -> Ran:
        self.commands.append(list(command))
        reply = self.replies[command[0]]
        if isinstance(reply, Exception):
            raise reply
        return reply


def saved(tool: str, code: int, stderr: str = "") -> Ran:
    return Ran(code, (SAVED / f"{tool}.json").read_text(encoding="utf-8"), stderr)


def summary(result: CheckResult) -> list[tuple[str, int, int, str, str]]:
    return [(f.file, f.line, f.end_line, f.rule, f.severity) for f in result.findings]


def test_ruff_reads_saved_output() -> None:
    result = ruff(SAVED, FILES, run=FakeRun({"ruff": saved("ruff", 1)}))
    assert result.failure is None
    assert summary(result) == [
        ("sample.py", 5, 5, "F401", "warning"),
        ("sample.py", 10, 10, "F841", "warning"),
        ("sample.py", 15, 15, "F841", "warning"),
        ("sample.py", 16, 16, "F821", "error"),
    ]
    undefined = result.findings[-1]
    assert undefined.check == "ruff"
    assert undefined.message == "Undefined name `undefined_name`"
    assert "sample.py:16:12" in undefined.proof
    assert "ruff check --isolated --select F" in undefined.proof
    assert [f.subject for f in result.findings] == [
        "not_a_real_package",
        "unused",
        "total",
        "undefined_name",
    ]
    assert result.unknowns == (
        "broken.py: ruff cannot parse it: Expected a parameter or the end of the parameter list",
    )


def test_pyright_reads_saved_output_and_drops_missing_imports() -> None:
    result = pyright(SAVED, FILES, PYTHON, run=FakeRun({"pyright": saved("pyright", 1)}))
    assert result.failure is None
    assert summary(result) == [
        ("sample.py", 14, 14, "reportCallIssue", "error"),
        ("sample.py", 15, 15, "reportAssignmentType", "error"),
        ("sample.py", 16, 16, "reportUndefinedVariable", "error"),
    ]
    assert "pyright 1.1.414" in result.findings[-1].proof
    assert "sample.py:16:12" in result.findings[-1].proof
    # The first quoted name in each message.
    assert [f.subject for f in result.findings] == [
        "Loader",
        "Literal['not a number']",
        "undefined_name",
    ]
    assert result.unknowns == ('broken.py: pyright cannot parse it: "(" was not closed',)


def test_semgrep_reads_saved_output() -> None:
    result = semgrep(SAVED, FILES, run=FakeRun({"semgrep": saved("semgrep", 0)}))
    assert result.failure is None
    assert summary(result) == [
        ("sample.py", 11, 11, "sql-built-from-strings", "error"),
        ("sample.py", 12, 12, "subprocess-shell-true", "error"),
        ("sample.py", 13, 13, "eval-on-input", "error"),
        ("sample.py", 14, 14, "yaml-unsafe-load", "error"),
    ]
    sql = result.findings[0]
    assert sql.message.startswith("The SQL passed to execute() is built from strings")
    assert "semgrep 1.190.0" in sql.proof
    assert 'conn.execute("SELECT * FROM t WHERE name = \'" + user + "\'")' in sql.proof
    assert sql.subject is None  # a pattern match names no function, so it joins nothing
    assert result.unknowns == ()


def test_commands_are_lists_with_absolute_paths() -> None:
    run = FakeRun(
        {"ruff": saved("ruff", 1), "pyright": saved("pyright", 1), "semgrep": saved("semgrep", 0)}
    )
    ruff(SAVED, FILES, run=run)
    pyright(SAVED, FILES, PYTHON, run=run)
    semgrep(SAVED, FILES, run=run)
    paths = [str(SAVED.absolute() / name) for name in FILES]
    flags = ["--isolated", "--no-cache", "--select", "F", "--output-format", "json"]
    assert run.commands == [
        ["ruff", "check", *flags, "--", *paths],
        # Pyright treats "--" as a file name, so it gets none; absolute paths never start with "-".
        ["pyright", "--outputjson", "--pythonpath", str(PYTHON), *paths],
        [
            "semgrep",
            "scan",
            "--metrics=off",
            "--disable-version-check",
            "--config",
            str(RULES),
            "--json",
            "--",
            *paths,
        ],
    ]


@pytest.mark.parametrize(
    ("tool", "code"), [("ruff", 2), ("pyright", 2), ("pyright", 3), ("pyright", 4), ("semgrep", 7)]
)
def test_documented_failure_codes_are_failures(tool: str, code: int) -> None:
    run = FakeRun({tool: Ran(code, "", "something went wrong")})
    result = getattr(tools, tool)(SAVED, FILES, *([PYTHON] if tool == "pyright" else []), run=run)
    assert result.findings == ()
    assert result.failure == f"{tool} exited with {code}: something went wrong"


def test_invalid_json_is_a_failure() -> None:
    result = ruff(SAVED, FILES, run=FakeRun({"ruff": Ran(0, "not json", "")}))
    assert result.failure is not None
    assert result.failure.startswith("ruff did not print valid JSON")


def test_missing_tool_and_timeout_are_failures() -> None:
    run = FakeRun(
        {"ruff": FileNotFoundError("ruff"), "pyright": subprocess.TimeoutExpired(["pyright"], 60)}
    )
    assert ruff(SAVED, FILES, run=run).failure == "ruff is not installed"
    timed_out = pyright(SAVED, FILES, PYTHON, run=run)
    assert timed_out.failure == "pyright took longer than 60 seconds"


def test_ruff_files_it_could_not_read_are_unknown() -> None:
    warning = "warning: Failed to lint sample.py: The system cannot find the path specified."
    result = ruff(SAVED, FILES, run=FakeRun({"ruff": Ran(0, "[]", warning)}))
    assert result.failure is None
    assert result.unknowns == (f"ruff: {warning}",)


def test_semgrep_files_it_did_not_scan_are_unknown() -> None:
    output = '{"version": "1.190.0", "results": [], "errors": [], "paths": {"scanned": []}}'
    result = semgrep(SAVED, ["sample.py"], run=FakeRun({"semgrep": Ran(0, output, "")}))
    assert result.unknowns == ("sample.py: semgrep did not scan it",)


def test_no_files_runs_nothing() -> None:
    run = FakeRun({})
    results = [ruff(SAVED, [], run), pyright(SAVED, [], PYTHON, run), semgrep(SAVED, [], run)]
    assert results == [CheckResult()] * 3
    assert run.commands == []


def test_run_command_gives_back_output_and_exit_code(tmp_path: Path) -> None:
    code = "import os, sys; print(os.getcwd()); print('ü', file=sys.stderr); sys.exit(3)"
    ran = run_command(["python", "-X", "utf8", "-c", code], tmp_path)
    assert (ran.code, ran.stderr) == (3, "ü\n")
    assert Path(ran.stdout.strip()) == tmp_path


def test_run_command_stops_a_tool_at_the_time_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "TIMEOUT", 1)
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_command(["python", "-c", "import time; time.sleep(30)"], tmp_path)
    assert time.monotonic() - started < 15


def test_run_command_does_not_wait_for_a_left_behind_process(tmp_path: Path) -> None:
    # The tool starts a child that keeps the tool's output open, as Jedi's helper or
    # Pyright's node process can. Waiting for the end of the output would wait for the child.
    leave_child = (
        "import subprocess, sys; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'], stdout=sys.stdout);"
        "print('done')"
    )
    started = time.monotonic()
    ran = run_command(["python", "-c", leave_child], tmp_path)
    assert (ran.code, ran.stdout) == (0, "done\n")
    assert time.monotonic() - started < 10


# Our Semgrep rules: one bad and one good example each, all checked by one real Semgrep run.
EXAMPLES = {
    "sql_plus": ('cur.execute("SELECT * FROM users WHERE name = \'" + name + "\'")', True),
    "sql_fstring": ("cur.execute(f\"SELECT * FROM users WHERE name = '{name}'\")", True),
    "sql_percent": ("cur.execute(\"SELECT * FROM users WHERE name = '%s'\" % name)", True),
    "sql_format": ("cur.execute(\"SELECT * FROM users WHERE name = '{}'\".format(name))", True),
    "sql_good": ('cur.execute("SELECT * FROM users WHERE name = ?", (name,))', False),
    "shell_bad": ('subprocess.run("ls " + name, shell=True)', True),
    "shell_good": ('subprocess.run("ls -l", shell=True)', False),
    "eval_bad": ("eval(name)", True),
    "eval_good": ('eval("1 + 2")', False),
    "yaml_bad": ("yaml.load(name, Loader=yaml.Loader)", True),
    "yaml_good": ("yaml.load(name, Loader=yaml.SafeLoader)", False),
}
RULE_OF = {
    "sql": "sql-built-from-strings",
    "shell": "subprocess-shell-true",
    "eval": "eval-on-input",
    "yaml": "yaml-unsafe-load",
}
HEADER = "import subprocess\n\nimport yaml\n\n\ndef f(cur, name):\n    "


@pytest.fixture(scope="module")
def rule_results(tmp_path_factory: pytest.TempPathFactory) -> CheckResult:
    repo = tmp_path_factory.mktemp("rules")
    for name, (code, _) in EXAMPLES.items():
        (repo / f"{name}.py").write_text(HEADER + code + "\n", encoding="utf-8")
    return semgrep(repo, [f"{name}.py" for name in EXAMPLES])


@pytest.mark.parametrize("name", EXAMPLES)
def test_rule_example(rule_results: CheckResult, name: str) -> None:
    assert rule_results.failure is None
    bad = EXAMPLES[name][1]
    rule = RULE_OF[name.split("_")[0]]
    found = [(f.rule, f.line) for f in rule_results.findings if f.file == f"{name}.py"]
    assert found == ([(rule, 7)] if bad else [])


def test_rules_ship_inside_the_package() -> None:
    assert RULES.is_file()
    assert RULES.parent.parent == Path(tools.__file__).parent
