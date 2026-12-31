"""Run Ruff, Pyright and Semgrep on changed files and turn their JSON reports into findings."""

import json
import os
import re
import shutil
import subprocess
import sysconfig
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from codecheck.finding import CheckResult, Finding, Severity

TIMEOUT = 60  # seconds per tool
RULES = Path(__file__).parent / "rules" / "python.yml"
RUFF_FLAGS = ("--isolated", "--no-cache", "--select", "F", "--output-format", "json")
RUFF_ERRORS = frozenset({"F821"})  # undefined name; other pyflakes codes, like unused names, warn
PYRIGHT_SKIPPED = frozenset({"reportMissingImports", "reportMissingModuleSource"})  # packages.py
RUFF_NAME = re.compile(r"`([^`]+)`")  # Ruff quotes names like `os`
PYRIGHT_NAME = re.compile(r'"([^"]+)"')  # Pyright quotes names like "os"
# Exit codes that still come with a full JSON report, as each tool's documentation lists them.
RUFF_OK = (0, 1)  # 2: invalid configuration, invalid options or an internal error
PYRIGHT_OK = (0, 1)  # 2: fatal error, 3: unreadable config file, 4: illegal parameters
SEMGREP_OK = (0, 1)  # 2: fatal error, 3: invalid target code, 4: invalid pattern, 5: bad YAML, ...


@dataclass(frozen=True)
class Ran:
    """What a finished tool gave back."""

    code: int
    stdout: str
    stderr: str


Run = Callable[[Sequence[str], Path], Ran]  # raises OSError or TimeoutExpired when it cannot run
Read = Callable[[Any, str, "Targets"], CheckResult]


@dataclass(frozen=True)
class Targets:
    """The files a tool was given, as paths relative to the repository root."""

    repo: Path
    names: tuple[str, ...]

    def name(self, reported: str) -> str | None:
        """Which given file a tool's path means. Tools print absolute paths in their own style."""
        path = reported.replace("\\", "/")
        matches = [name for name in self.names if path == name or path.endswith("/" + name)]
        return max(matches, key=len, default=None)

    def source_line(self, name: str, number: int) -> str:
        try:
            lines = (self.repo / name).read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):
            return ""
        return lines[number - 1].strip() if 0 < number <= len(lines) else ""


def run_command(command: Sequence[str], cwd: Path) -> Ran:
    """Run a tool installed next to codecheck, or else on PATH. Never through a shell."""
    search = os.pathsep.join([sysconfig.get_path("scripts"), os.environ.get("PATH", "")])
    found = shutil.which(command[0], path=search)
    if found is None:
        raise FileNotFoundError(command[0])
    # Output goes to files, not pipes. A process the tool leaves behind, or one that another
    # thread starts at the same moment (Jedi's helper does on Windows), can keep a pipe open,
    # and waiting for the end of the output would then wait forever, past the time limit.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(
            [found, *command[1:]], cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err
        )
        try:
            code = process.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        return Ran(code, _text(out), _text(err))


def _text(file: IO[bytes]) -> str:
    file.seek(0)
    return file.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


def ruff(repo: Path, files: Sequence[str], run: Run = run_command) -> CheckResult:
    command = ["ruff", "check", *RUFF_FLAGS, "--", *_absolute(repo, files)]
    return _check("ruff", command, Targets(repo, _names(files)), RUFF_OK, _read_ruff, run)


def pyright(repo: Path, files: Sequence[str], python: Path, run: Run = run_command) -> CheckResult:
    """`python` is the project's interpreter, so Pyright sees the project's packages."""
    # Pyright reads "--" as a file name, so it gets none. Absolute paths never start with "-".
    command = ["pyright", "--outputjson", "--pythonpath", str(python), *_absolute(repo, files)]
    return _check("pyright", command, Targets(repo, _names(files)), PYRIGHT_OK, _read_pyright, run)


def semgrep(repo: Path, files: Sequence[str], run: Run = run_command) -> CheckResult:
    command = [
        "semgrep",
        "scan",
        "--metrics=off",
        "--disable-version-check",
        "--config",
        str(RULES),
        "--json",
        "--",
        *_absolute(repo, files),
    ]
    return _check("semgrep", command, Targets(repo, _names(files)), SEMGREP_OK, _read_semgrep, run)


def _names(files: Sequence[str]) -> tuple[str, ...]:
    return tuple(name.replace("\\", "/") for name in files)


def _absolute(repo: Path, files: Sequence[str]) -> list[str]:
    return [str(repo.absolute() / name) for name in files]


def _check(
    tool: str, command: list[str], targets: Targets, ok: tuple[int, ...], read: Read, run: Run
) -> CheckResult:
    if not targets.names:
        return CheckResult()
    try:
        ran = run(command, targets.repo)
    except FileNotFoundError:
        return CheckResult(failure=f"{tool} is not installed")
    except subprocess.TimeoutExpired:
        return CheckResult(failure=f"{tool} took longer than {TIMEOUT} seconds")
    except OSError as error:
        return CheckResult(failure=f"cannot run {tool}: {error}")
    if ran.code not in ok:
        return CheckResult(failure=f"{tool} exited with {ran.code}: {_tail(ran.stderr)}")
    try:
        data = json.loads(ran.stdout)
    except ValueError:
        return CheckResult(failure=f"{tool} did not print valid JSON: {_tail(ran.stderr)}")
    try:
        return read(data, ran.stderr, targets)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return CheckResult(failure=f"cannot read the JSON from {tool}: {error!r}")


def _tail(text: str) -> str:
    return text.strip()[-500:] or "no error message"


def _read_ruff(data: Any, stderr: str, targets: Targets) -> CheckResult:
    findings: list[Finding] = []
    unknowns: list[str] = []
    unparsed: dict[str, str] = {}
    for item in data:
        name = targets.name(item["filename"])
        code = item["code"] or ""
        if name is None:
            unknowns.append(f"ruff reported a file it was not given: {item['filename']}")
        elif not code.startswith("F"):  # "invalid-syntax": the file cannot be checked
            unparsed.setdefault(name, item["message"])
        else:
            findings.append(_ruff_finding(name, code, item))
    unknowns += [f"{name}: ruff cannot parse it: {message}" for name, message in unparsed.items()]
    # Ruff only warns about a file it cannot read, and still exits 0 with no findings for it.
    unknowns += [
        f"ruff: {line.strip()}" for line in stderr.splitlines() if "Failed to lint" in line
    ]
    return CheckResult(tuple(findings), tuple(unknowns))


def _ruff_finding(name: str, code: str, item: Any) -> Finding:
    line, column = item["location"]["row"], item["location"]["column"]
    end = max(line, item["end_location"]["row"])
    severity: Severity = "error" if code in RUFF_ERRORS else "warning"
    command = "ruff check --isolated --select F"
    proof = f"`{command}` reported {code} at {name}:{line}:{column}: {item['message']}"
    subject = _quoted(RUFF_NAME, item["message"])
    return Finding(name, line, end, "ruff", code, severity, item["message"], proof, None, subject)


def _read_pyright(data: Any, stderr: str, targets: Targets) -> CheckResult:
    findings: list[Finding] = []
    unknowns: list[str] = []
    unparsed: dict[str, str] = {}
    for item in data["generalDiagnostics"]:
        rule = item.get("rule")
        if rule in PYRIGHT_SKIPPED or item["severity"] not in ("error", "warning"):
            continue
        name = targets.name(item["file"])
        if name is None:
            unknowns.append(f"pyright reported a file it was not given: {item['file']}")
        elif rule is None:  # syntax errors carry no rule: the file cannot be checked
            unparsed.setdefault(name, item["message"])
        else:
            findings.append(_pyright_finding(name, rule, item, data["version"]))
    unknowns += [
        f"{name}: pyright cannot parse it: {message}" for name, message in unparsed.items()
    ]
    return CheckResult(tuple(findings), tuple(unknowns))


def _pyright_finding(name: str, rule: str, item: Any, version: str) -> Finding:
    start, end = item["range"]["start"], item["range"]["end"]
    line = start["line"] + 1  # Pyright counts lines and characters from 0
    severity: Severity = "error" if item["severity"] == "error" else "warning"
    where = f"{name}:{line}:{start['character'] + 1}"
    proof = f"pyright {version} reported {rule} at {where}: {item['message']}"
    end_line = max(line, end["line"] + 1)
    subject = _quoted(PYRIGHT_NAME, item["message"])
    message = item["message"]
    return Finding(name, line, end_line, "pyright", rule, severity, message, proof, None, subject)


def _quoted(pattern: re.Pattern[str], message: str) -> str | None:
    """The first quoted name in a message, which is the name the problem is about."""
    match = pattern.search(message)
    return match[1] if match else None


def _read_semgrep(data: Any, stderr: str, targets: Targets) -> CheckResult:
    scanned = {targets.name(path) for path in data["paths"]["scanned"]}
    unknowns = [f"{name}: semgrep did not scan it" for name in targets.names if name not in scanned]
    unknowns += [f"semgrep: {error.get('message', error)}" for error in data["errors"]]
    findings: list[Finding] = []
    for item in data["results"]:
        name = targets.name(item["path"])
        if name is None:
            unknowns.append(f"semgrep reported a file it was not given: {item['path']}")
        else:
            findings.append(_semgrep_finding(name, item, data["version"], targets))
    return CheckResult(tuple(findings), tuple(unknowns))


def _semgrep_finding(name: str, item: Any, version: str, targets: Targets) -> Finding:
    rule = item["check_id"].rsplit(".", 1)[-1]  # Semgrep puts the config's path before the id
    line, column = item["start"]["line"], item["start"]["col"]
    end = max(line, item["end"]["line"])
    severity: Severity = "error" if item["extra"]["severity"] == "ERROR" else "warning"
    proof = f"semgrep {version} rule {rule} ({RULES.name}) matched {name}:{line}:{column}"
    code = targets.source_line(name, line)
    if code:
        proof += f": {code}"
    return Finding(name, line, end, "semgrep", rule, severity, item["extra"]["message"], proof)
