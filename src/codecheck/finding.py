"""The one shape every check reports in: a Finding, grouped into a CheckResult."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

Severity = Literal["error", "warning"]
SEVERITIES: tuple[str, ...] = ("error", "warning")
OPTIONAL = frozenset({"suggestion", "subject"})


@dataclass(frozen=True)
class Finding:
    """One reported problem. `proof` is required: no proof, no report.

    `subject` is the function, argument, package or other name the problem is about, when
    there is one. Findings about the same subject on the same line are the same problem.
    """

    file: str
    line: int
    end_line: int
    check: str
    rule: str
    severity: Severity
    message: str
    proof: str
    suggestion: str | None = None
    subject: str | None = None

    def __post_init__(self) -> None:
        # The class is frozen, so the normal `self.file = ...` is blocked here.
        object.__setattr__(self, "file", self.file.replace("\\", "/"))
        _check_file(self.file)
        _check_lines(self.line, self.end_line)
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}, got {self.severity!r}")
        if not self.proof.strip():
            raise ValueError("proof must not be empty: a finding without proof is not reported")

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> "Finding":
        names = {f.name for f in fields(cls)}
        missing = sorted(names - OPTIONAL - data.keys())
        unknown = sorted(data.keys() - names)
        if missing:
            raise ValueError(f"finding is missing fields: {missing}")
        if unknown:
            raise ValueError(f"finding has unknown fields: {unknown}")
        return cls(**data)  # type: ignore[arg-type]


@dataclass(frozen=True)
class CheckResult:
    """What one check returns. `unknowns` are cases it could not decide; they are never bugs."""

    findings: tuple[Finding, ...] = ()
    unknowns: tuple[str, ...] = ()
    failure: str | None = None

    def __post_init__(self) -> None:
        if self.failure is not None and not self.failure.strip():
            raise ValueError("failure must give a reason, or be None")


def _check_file(file: str) -> None:
    if not file:
        raise ValueError("file must not be empty")
    path = PurePosixPath(file)
    if path.is_absolute() or PureWindowsPath(file).drive or ".." in path.parts:
        raise ValueError(f"file must be relative to the repository root, got {file!r}")


def _check_lines(line: int, end_line: int) -> None:
    for value in (line, end_line):
        if type(value) is not int:
            raise ValueError(f"line numbers must be integers, got {value!r}")
    if line < 1 or end_line < line:
        raise ValueError(f"need 1 <= line <= end_line, got line={line}, end_line={end_line}")
