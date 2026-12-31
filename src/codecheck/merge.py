"""Keep findings on changed lines, join the ones about the same problem, and sort them.

Before that, a functions error must be confirmed by Pyright (see confirm_with_pyright).
"""

from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace

from codecheck.finding import SEVERITIES, CheckResult, Finding

Key = tuple[str, ...]


def merge(
    results: Iterable[CheckResult], changed: Mapping[str, AbstractSet[int]]
) -> tuple[Finding, ...]:
    """`changed` maps each changed file to its added or edited lines."""
    groups: dict[Key, list[Finding]] = {}
    for result in results:
        for finding in result.findings:
            if _touches(finding, changed.get(finding.file, frozenset())):
                groups.setdefault(_key(finding), []).append(finding)
    joined = [_join(group) for group in groups.values()]
    return tuple(sorted(joined, key=lambda f: (SEVERITIES.index(f.severity), f.file, f.line)))


def confirm_with_pyright(functions: CheckResult, pyright: CheckResult) -> CheckResult:
    """Keep a functions error only when Pyright reports the same name on the same line.

    Jedi reads a method typed as returning Self as returning the class that defines it, so
    Path("a") / "b" looks like a PurePath, which has no write_text: a real method looks
    missing. Pyright reads Self correctly. When the two disagree, or Pyright did not run, the
    call cannot be decided, so it becomes unknown. Warnings are left as they are.
    """
    kept: list[Finding] = []
    unknowns = list(functions.unknowns)
    for finding in functions.findings:
        confirmed = pyright.failure is None and any(_agrees(f, finding) for f in pyright.findings)
        if finding.severity != "error" or confirmed:
            kept.append(finding)
        else:
            unknowns.append(
                f"{finding.file}:{finding.line}: {finding.message} {_why(finding, pyright)}"
            )
    return replace(functions, findings=tuple(kept), unknowns=tuple(unknowns))


def _agrees(theirs: Finding, ours: Finding) -> bool:
    """Pyright reports the same name on the same line, or, for a wrong argument, the call."""
    if (theirs.file, theirs.line) != (ours.file, ours.line):
        return False
    if theirs.subject == ours.subject:
        return True
    # With overloads Pyright names the function, not the argument:
    # 'No overloads for "open" match the provided arguments'.
    names_the_call = f"{theirs.subject}()" in ours.message
    return ours.rule == "unknown-argument" and theirs.rule == "reportCallIssue" and names_the_call


def _why(finding: Finding, pyright: CheckResult) -> str:
    if pyright.failure is not None:
        return "Not reported: Pyright did not run, so it could not confirm."
    return f"Not reported: Pyright does not report {finding.subject!r} on this line."


def _touches(finding: Finding, lines: AbstractSet[int]) -> bool:
    return not lines.isdisjoint(range(finding.line, finding.end_line + 1))


def _key(finding: Finding) -> Key:
    """Same file, line and subject is the same problem. Without a subject, only an identical
    finding from the same rule is; two different problems on one line stay apart."""
    if finding.subject is not None:
        return (finding.file, str(finding.line), finding.subject)
    return (finding.file, str(finding.line), finding.check, finding.rule, finding.message)


def _join(group: list[Finding]) -> Finding:
    # min() keeps the first of the most severe, so the order the checks ran in breaks ties.
    first = min(group, key=lambda f: SEVERITIES.index(f.severity))
    others = [f for f in group if f is not first]
    proofs = _unique([f"{f.check}/{f.rule}: {f.proof}" for f in [first, *others]])
    if len(proofs) == 1:
        return first
    return replace(
        first,
        end_line=max(f.end_line for f in group),
        proof="\n".join(proofs),
        suggestion=next((f.suggestion for f in [first, *others] if f.suggestion), None),
    )


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))
