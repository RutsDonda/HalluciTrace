"""The codecheck command: check the lines a Git change adds or edits, and print what it finds."""

import argparse
import json
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from codecheck import diff, packages, tools
from codecheck.changed import ChangedCode, analyse
from codecheck.diff import ChangedFile, GitError
from codecheck.finding import CheckResult, Finding
from codecheck.functions import check_calls
from codecheck.merge import merge
from codecheck.packages import PyPI, check_imports, check_requirements

# Control characters (keeping tab and newline) and the marks that reverse text direction.
# In text from the repository they could move the cursor, clear the screen or hide words.
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
VENVS = (".venv", "venv")
INTERPRETERS = (Path("Scripts") / "python.exe", Path("bin") / "python")
LIMITED = (
    "No project Python found in {root} ({places}), so function checks are limited: they only "
    "know the standard library and the packages installed with codecheck. "
    "Use --python PATH to name the project's Python."
)
PROOF = "    proof: "

Task = Callable[[], CheckResult]


class BadInput(Exception):
    """The command cannot run as asked. codecheck exits with 2."""


@dataclass(frozen=True)
class Source:
    """A changed Python file: what changed, its text, and the code on its changed lines."""

    change: ChangedFile
    text: str
    code: ChangedCode


def main(argv: Sequence[str] | None = None, pypi: PyPI | None = None) -> int:
    """Run the command. `pypi` lets tests stand in for the real PyPI."""
    args = _parser().parse_args(argv)
    started = time.perf_counter()
    try:
        root, changes = _changes(args.repo, args.base)
        python, notes = _python(root, args.python)
        sources, dependencies = _read(root, changes)
    except BadInput as error:
        print(f"codecheck: error: {clean(str(error))}", file=sys.stderr)
        return 2
    if pypi is None:
        pypi = PyPI(fetch=no_network if args.offline else packages.http_get)
    results = run_checks(_tasks(root, sources, dependencies, python, pypi))
    findings = merge(results.values(), {change.path: change.lines for change in changes})
    seconds = time.perf_counter() - started
    if args.json:
        text = _json(findings, results, seconds, notes)
    else:
        text = render(findings, results, seconds, notes)
    _print(text)
    return exit_code(findings, results)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codecheck", description="Check AI-written Python code and prove each bug reported."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("diff", help="check the lines a Git change adds or edits")
    command.add_argument("--repo", type=Path, default=Path("."), help="repository (default: .)")
    command.add_argument(
        "--base", default="HEAD", help="compare with this revision (default: HEAD)"
    )
    command.add_argument("--python", type=Path, help="the project's Python (default: its .venv)")
    command.add_argument("--json", action="store_true", help="print the report as JSON")
    command.add_argument(
        "--offline", action="store_true", help="never ask PyPI; those packages become unknown"
    )
    return parser


def no_network(url: str) -> tuple[int, bytes]:
    """The PyPI fetch used with --offline. Packages it is asked about become unknown."""
    raise OSError(f"--offline: did not ask {url}")


def _changes(repo: Path, base: str) -> tuple[Path, list[ChangedFile]]:
    if not repo.is_dir():
        raise BadInput(f"{repo} is not a folder")
    try:
        root = diff.repository_root(repo)
        return root, diff.changed_files(root, base)
    except (GitError, ValueError, OSError) as error:
        raise BadInput(f"cannot read the Git change in {repo}: {error}") from error


def _python(root: Path, given: Path | None) -> tuple[Path, list[str]]:
    """The project's Python, and a note when codecheck has to use its own instead."""
    if given is not None:
        if not given.is_file():
            raise BadInput(f"there is no Python at {given}")
        return given, []
    found = find_python(root)
    if found is not None:
        return found, []
    places = ", ".join(str(Path(venv) / exe) for venv in VENVS for exe in INTERPRETERS)
    return Path(sys.executable), [LIMITED.format(root=root, places=places)]


def find_python(root: Path) -> Path | None:
    """The interpreter of a virtual environment kept in the repository, such as .venv."""
    for venv in VENVS:
        for exe in INTERPRETERS:
            if (root / venv / exe).is_file():
                return root / venv / exe
    return None


def _read(root: Path, changes: list[ChangedFile]) -> tuple[list[Source], list[Source]]:
    sources: list[Source] = []
    dependencies: list[Source] = []
    for change in changes:
        try:
            text = (root / change.path).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise BadInput(f"cannot read {change.path}: {error}") from error
        if diff.is_dependency_file(change.path):
            dependencies.append(Source(change, text, analyse("", frozenset())))
        else:
            code = analyse(text, change.lines, change.deleted_after)
            sources.append(Source(change, text, code))
    return sources, dependencies


def _tasks(
    root: Path, sources: list[Source], dependencies: list[Source], python: Path, pypi: PyPI
) -> dict[str, Task]:
    files = [source.change.path for source in sources]
    return {
        "packages": lambda: _packages(root, sources, dependencies, python, pypi),
        "functions": lambda: _functions(root, sources, python),
        "ruff": lambda: tools.ruff(root, files),
        "pyright": lambda: tools.pyright(root, files, python),
        "semgrep": lambda: tools.semgrep(root, files),
    }


def _packages(
    root: Path, sources: list[Source], dependencies: list[Source], python: Path, pypi: PyPI
) -> CheckResult:
    # One PyPI object is used by this one thread only, so its in-memory answers stay simple.
    results = [
        check_imports(source.change.path, source.code.imports, root, python, pypi)
        for source in sources
        if source.code.imports
    ]
    results += [
        check_requirements(dep.change.path, dep.text, dep.change.lines, pypi)
        for dep in dependencies
    ]
    return _combine(results)


def _functions(root: Path, sources: list[Source], python: Path) -> CheckResult:
    return _combine(
        check_calls(source.change.path, source.text, source.code.calls, root, python)
        for source in sources
        if source.code.calls
    )


def _combine(results: Iterable[CheckResult]) -> CheckResult:
    found = list(results)
    failures = list(dict.fromkeys(r.failure for r in found if r.failure))
    return CheckResult(
        tuple(f for r in found for f in r.findings),
        tuple(u for r in found for u in r.unknowns),
        "; ".join(failures) or None,
    )


def run_checks(tasks: Mapping[str, Task]) -> dict[str, CheckResult]:
    """Run each check in its own thread. One that crashes fails; the others still finish."""
    with ThreadPoolExecutor(max_workers=max(1, len(tasks))) as pool:
        futures = {name: pool.submit(_safely, task) for name, task in tasks.items()}
    return {name: future.result() for name, future in futures.items()}


def _safely(task: Task) -> CheckResult:
    try:
        return task()
    except Exception as error:  # noqa: BLE001 - a bug in one check must not stop the others
        return CheckResult(failure=f"crashed: {error!r}")


def exit_code(findings: Sequence[Finding], results: Mapping[str, CheckResult]) -> int:
    """1 for any error, else 2 when a check failed, else 0. Errors win over a failed check."""
    if any(finding.severity == "error" for finding in findings):
        return 1
    if any(result.failure for result in results.values()):
        return 2
    return 0


def clean(text: str) -> str:
    """Remove terminal control characters from text that may come from the repository."""
    return CONTROL.sub("", text)


def render(
    findings: Sequence[Finding],
    results: Mapping[str, CheckResult],
    seconds: float,
    notes: Sequence[str],
) -> str:
    lines = [f"Note: {clean(note)}" for note in notes] + ([""] if notes else [])
    for finding in findings:
        lines += [*_block(finding), ""]
    failed = [
        f"Check failed: {name}: {clean(r.failure)}" for name, r in results.items() if r.failure
    ]
    lines += [*failed, ""] if failed else []
    if not findings:
        lines.append("No problems found by these checks.")
    lines.append(_summary(findings, results, seconds))
    return "\n".join(lines)


def _block(finding: Finding) -> list[str]:
    head = f"{finding.file}:{finding.line}: {finding.severity}: {finding.rule} ({finding.check})"
    lines = [clean(head)]
    lines += ["    " + line for line in clean(finding.message).split("\n")]
    first, *rest = clean(finding.proof).split("\n")
    lines += [PROOF + first] + [" " * len(PROOF) + line for line in rest]
    if finding.suggestion:
        lines.append(f"    suggestion: {clean(finding.suggestion)}")
    return lines


def _summary(
    findings: Sequence[Finding], results: Mapping[str, CheckResult], seconds: float
) -> str:
    errors = sum(1 for finding in findings if finding.severity == "error")
    warnings = len(findings) - errors
    unknown = sum(len(result.unknowns) for result in results.values())
    failed = sum(1 for result in results.values() if result.failure)
    counts = f"{_plural(errors, 'error')}, {_plural(warnings, 'warning')}"
    return (
        f"Findings: {len(findings)} ({counts}). Could not be checked: {unknown}. "
        f"Checks failed: {failed}. Time: {seconds:.1f} s."
    )


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _json(
    findings: Sequence[Finding],
    results: Mapping[str, CheckResult],
    seconds: float,
    notes: Sequence[str],
) -> str:
    """JSON escapes every control character, so this output is safe to print as it is."""
    report = {
        "findings": [finding.to_dict() for finding in findings],
        "unknowns": [f"{name}: {u}" for name, r in results.items() for u in r.unknowns],
        "failures": {name: r.failure for name, r in results.items() if r.failure},
        "notes": list(notes),
        "seconds": round(seconds, 2),
    }
    return json.dumps(report, indent=2)


def _print(text: str) -> None:
    # A Windows console may not hold every character a repository can contain.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="backslashreplace")
    print(text)
