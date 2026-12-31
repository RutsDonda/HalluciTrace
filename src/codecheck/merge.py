"""Keep findings on changed lines, join the ones about the same problem, and sort them."""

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
