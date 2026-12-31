"""Check that called functions and their keyword arguments exist, using Jedi."""

import difflib
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from importlib.metadata import Distribution, distributions
from inspect import Parameter
from pathlib import Path, PurePosixPath

import jedi
from jedi.api.classes import BaseName, Signature

from codecheck.changed import Call
from codecheck.finding import CheckResult, Finding, Severity
from codecheck.packages import site_packages

CHECK = "functions"
IDENTIFIER = re.compile(r"\w+")
KEYWORD_KINDS = (Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)


@dataclass(frozen=True)
class Context:
    """What every call in one file is checked with."""

    file: str
    script: jedi.Script
    repo: Path
    python_version: str
    libraries: dict[str, str]

    def library(self, name: BaseName) -> str:
        """Where a name comes from, with a version when it is installed: "requests 2.34.2"."""
        module = name.module_name or ""
        top = module.split(".")[0]
        if top in sys.stdlib_module_names:
            return f"Python {self.python_version} standard library"
        if top in self.libraries:
            return self.libraries[top]
        path = name.module_path
        if path is not None and path.is_relative_to(self.repo):
            return "this repository"
        return f"module {module}"

    def finding(
        self,
        call: Call,
        rule: str,
        severity: Severity,
        message: str,
        proof: str,
        suggestion: str | None,
        subject: str,
    ) -> Finding:
        """`subject` is the function or keyword name the finding is about."""
        line = call.line
        return Finding(
            self.file, line, line, CHECK, rule, severity, message, proof, suggestion, subject
        )


def check_calls(
    file: str, source: str, calls: Iterable[Call], repo: Path, python: Path
) -> CheckResult:
    """Check the function and keyword names of each call. `python` is the project's interpreter."""
    try:
        # Never load compiled modules found in the repository: that would run its code.
        project = jedi.Project(repo, environment_path=str(python), load_unsafe_extensions=False)
        environment = project.get_environment()
    except jedi.InvalidPythonEnvironment as error:
        return CheckResult(failure=f"cannot use the Python at {python}: {error}")
    context = Context(
        file=file.replace("\\", "/"),
        script=jedi.Script(source, path=repo / file, project=project),
        repo=repo.absolute(),
        python_version="{}.{}.{}".format(*environment.version_info),
        libraries=installed_libraries(site_packages(Path(environment.executable))),
    )
    lines = source.split("\n")
    findings: list[Finding] = []
    unknowns: list[str] = []
    for call in calls:
        line = lines[call.line - 1]
        name = _called_name(line, call.column)
        try:
            result = _judge(call, name, line, context)
        # Jedi can raise anything from deep inside its inference; only this call is lost.
        except Exception as error:  # noqa: BLE001
            result = f"Jedi failed on {name!r}: {error!r}"
        if isinstance(result, str):
            unknowns.append(f"{context.file}:{call.line}: {result}")
        else:
            findings.extend(result)
    return CheckResult(tuple(findings), tuple(unknowns))


@cache
def installed_libraries(sites: tuple[Path, ...]) -> dict[str, str]:
    """Each top-level module of the installed distributions, with "name version" of its owner."""
    found: dict[str, str] = {}
    for dist in distributions(path=[str(site) for site in sites]):
        for module in _top_modules(dist):
            found.setdefault(module, f"{dist.name} {dist.version}")
    return found


def _top_modules(dist: Distribution) -> set[str]:
    """From top_level.txt, or else from the installed files that RECORD lists."""
    listed = (dist.read_text("top_level.txt") or "").split()
    if listed:
        return set(listed)
    return {PurePosixPath(file).parts[0].split(".")[0] for file in dist.files or ()}


def _called_name(line: str, column: int) -> str:
    match = IDENTIFIER.match(line, column)
    return match[0] if match is not None else ""


def _judge(call: Call, name: str, line: str, context: Context) -> list[Finding] | str:
    """The findings for one call, or the reason it is unknown (as text)."""
    definitions = context.script.goto(call.line, call.column, follow_imports=True)
    if definitions:
        return _check_keywords(call, name, line, definitions[0], context)
    dot = _dot(line, call.column)
    if dot is None:
        return f"Jedi finds no definition of {name!r}"
    # An empty goto is no proof: Jedi also finds nothing on objects it does not know.
    return _check_member(call, name, dot, context)


def _dot(line: str, column: int) -> int | None:
    """The column of the dot in `obj.name`, or None when the name is not called on an object."""
    before = line[:column].rstrip()
    return len(before) - 1 if before.endswith(".") else None


def _check_member(call: Call, name: str, dot: int, context: Context) -> list[Finding] | str:
    members = context.script.complete(call.line, dot + 1)
    names = {member.name for member in members}
    if not names:
        return f"cannot check {name!r}: Jedi does not know the object it is called on"
    if name in names:
        return f"Jedi lists {name!r} as a member but cannot find its definition"
    owners = context.script.infer(call.line, dot)
    if not owners:
        return f"cannot check {name!r}: Jedi lists members but cannot name the object"
    owner = " or ".join(_describe(item) for item in owners)
    proof = (
        f"{context.library(owners[0])}; Jedi lists {len(names)} members of {owner}, "
        f"and {name!r} is not one of them"
    )
    suggestion = _closest(name, (item for item in names if not item.startswith("__")))
    hook = next((member for member in members if member.name == "__getattr__"), None)
    if hook is None:
        message = f"{owner} has no attribute {name!r}."
        severity: Severity = "error"
    else:
        # __getattr__ may answer any name, so a missing member is only a warning.
        message = f"{name!r} is not a member of {owner}, but its __getattr__ may accept any name."
        proof += f"; {hook.full_name} exists, so the name may still work when the code runs"
        severity = "warning"
    return [context.finding(call, "unknown-function", severity, message, proof, suggestion, name)]


def _describe(name: BaseName) -> str:
    full = name.full_name or name.name
    if name.type == "module":
        return f"module {full}"
    if name.type == "instance":
        return f"{full} instance"
    return f"{name.type} {full}"


def _check_keywords(
    call: Call, name: str, line: str, definition: BaseName, context: Context
) -> list[Finding] | str:
    if not call.keywords:
        return []
    bracket = _bracket(line, call.column + len(name))
    if bracket is None:
        return f"cannot find the opening bracket of the call to {name!r}"
    signatures = _unique(context.script.get_signatures(call.line, bracket + 1))
    if not signatures:
        return f"Jedi gives no signature for {name!r}"
    params = [param for signature in signatures for param in signature.params]
    if any(param.kind == Parameter.VAR_KEYWORD for param in params):
        return []
    accepted = {param.name for param in params if param.kind in KEYWORD_KINDS}
    full = definition.full_name or name
    shown = " | ".join(signature.to_string() for signature in signatures)
    findings = []
    for keyword in call.keywords:
        if keyword in accepted:
            continue
        message = f"{full}() has no keyword argument {keyword!r}."
        proof = (
            f"{context.library(definition)}; {full} has the signature {shown}; "
            f"none takes {keyword!r} or **kwargs"
        )
        suggestion = _closest(keyword, accepted)
        findings.append(
            context.finding(call, "unknown-argument", "error", message, proof, suggestion, keyword)
        )
    return findings


def _bracket(line: str, end: int) -> int | None:
    """The column of the "(" that follows the called name, when it is on the same line."""
    rest = line[end:]
    stripped = rest.lstrip()
    return end + len(rest) - len(stripped) if stripped.startswith("(") else None


def _unique(signatures: list[Signature]) -> list[Signature]:
    """Overloads that Jedi finds more than once are shown once."""
    return list({signature.to_string(): signature for signature in signatures}.values())


def _closest(name: str, candidates: Iterable[str]) -> str | None:
    matches = difflib.get_close_matches(name, list(candidates), n=1)
    return matches[0] if matches else None
