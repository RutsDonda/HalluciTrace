"""Run the planted Phase 2 benchmark through codecheck diff and score it.

Each case is written as an untracked file in a temporary Git repository and checked with the
same code as `codecheck diff --json`. An invented package, function or argument counts as
caught only when the expected rule is reported on the case's line. A real case is a false
alarm when any finding is reported in its files.

Usage: python -m eval.planted [--cases benchmarks/planted.jsonl] [--out results/planted.json]
           [--python PATH] [--batch 25] [--offline]
"""

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import codecheck
from codecheck.cli import main as codecheck_main
from eval.run import git_commit
from eval.sample import read_jsonl

KINDS = ("package", "function", "argument")
VERSIONED = ("jedi", "ruff", "pyright", "semgrep", "pandas", "numpy", "requests", "PyYAML")

Case = dict[str, Any]
Report = dict[str, Any]


def case_path(case: Case) -> str:
    """Where the case's code is written: its own `path`, or cases/<id>.py."""
    return case.get("path") or f"cases/{case['id'].replace('-', '_')}.py"


def case_files(case: Case) -> set[str]:
    return {case_path(case), *case.get("files", {})}


def write_repo(root: Path, cases: Sequence[Case]) -> None:
    """A Git repository with one empty commit; every case file is a new, untracked file."""
    git = [
        "git",
        "-C",
        str(root),
        "-c",
        "user.name=planted",
        "-c",
        "user.email=planted@example.com",
    ]
    subprocess.run([*git, "init", "-q"], check=True, capture_output=True)
    subprocess.run(
        [*git, "commit", "-q", "--allow-empty", "-m", "start"], check=True, capture_output=True
    )
    for case in cases:
        for name, text in {case_path(case): case["code"], **case.get("files", {})}.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


def run_codecheck(root: Path, python: Path, offline: bool) -> Report:
    """Run `codecheck diff --json` on the repository, in this process, and read its report."""
    argv = ["diff", "--repo", str(root), "--python", str(python), "--json"]
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = codecheck_main([*argv, "--offline"] if offline else argv)
    report = json.loads(output.getvalue())
    report["exit_code"] = code
    return report


def batches(cases: Sequence[Case], size: int) -> Iterator[Sequence[Case]]:
    for start in range(0, len(cases), size):
        yield cases[start : start + size]


def run_cases(cases: Sequence[Case], python: Path, batch: int, offline: bool) -> list[Report]:
    reports = []
    for group in batches(cases, batch):
        with tempfile.TemporaryDirectory(prefix="planted-") as folder:
            root = Path(folder)
            write_repo(root, group)
            reports.append(run_codecheck(root, python, offline))
    return reports


def is_caught(case: Case, finding: Report) -> bool:
    """The expected rule on the case's line, as the finding's own rule or a joined proof."""
    on_line = finding["line"] <= case["line"] <= finding["end_line"]
    rules = finding["rule"] == case["expected"] or f"/{case['expected']}: " in finding["proof"]
    return finding["file"] == case_path(case) and on_line and rules


def judge(case: Case, report: Report) -> Report:
    """What happened to one case: its status, the findings in its files, and its unknowns."""
    files = case_files(case)
    findings = [f for f in report["findings"] if f["file"] in files]
    where = f"{case_path(case)}:{case['line']}:"
    unknowns = [u for u in report["unknowns"] if where in u]
    if case["expected"]:
        status = "caught" if any(is_caught(case, f) for f in findings) else "missed"
    else:
        status = "false alarm" if findings else "clean"
    shown = [
        f"{f['file']}:{f['line']} {f['severity']} {f['rule']}: {f['message']}" for f in findings
    ]
    return {
        "id": case["id"],
        "kind": case["kind"],
        "expected": case["expected"],
        "status": status,
        "findings": shown,
        "unknowns": unknowns,
    }


def summarise(cases: Sequence[Case], judged: Sequence[Report]) -> Report:
    fakes = [j for j in judged if j["expected"]]
    reals = [j for j in judged if not j["expected"]]
    return {
        "caught": _count(fakes, "caught"),
        "caught_by_kind": {
            kind: _count([j for j in fakes if j["kind"] == kind], "caught") for kind in KINDS
        },
        "false_alarms": _count(reals, "false alarm"),
        "false_alarms_by_kind": {
            kind: _count([j for j in reals if j["kind"] == kind], "false alarm") for kind in KINDS
        },
        "unknown": [j["id"] for j in judged if j["unknowns"]],
        "wrong": [j["id"] for j in judged if j["status"] in ("missed", "false alarm")],
        "cases": len(cases),
    }


def _count(judged: Sequence[Report], status: str) -> dict[str, int]:
    return {"count": sum(1 for j in judged if j["status"] == status), "of": len(judged)}


def codecheck_source(checkout: Path) -> Path:
    """The folder codecheck was imported from; stop unless it is the checkout's src/codecheck.

    git_commit() records the commit of the current folder, so the code that runs must come from
    that folder too. An editable install made from another checkout would run its code instead.
    """
    source = Path(codecheck.__file__).resolve().parent
    expected = (checkout / "src" / "codecheck").resolve()
    if source != expected:
        raise SystemExit(
            f"codecheck is imported from {source}, not from {expected}.\n"
            "Run with PYTHONPATH=src, or run `pip install -e .` in this checkout."
        )
    return source


def versions() -> dict[str, str]:
    found = {"python": sys.version.split()[0], "codecheck": codecheck.__version__}
    for name in VERSIONED:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = "not installed"
    return found


def format_summary(summary: Report, judged: Sequence[Report], failures: Sequence[str]) -> str:
    def share(part: dict[str, int]) -> str:
        return f"{part['count']} of {part['of']}"

    lines = [f"caught: {share(summary['caught'])}"]
    lines += [f"  {kind}: {share(part)}" for kind, part in summary["caught_by_kind"].items()]
    lines.append(f"false alarms: {share(summary['false_alarms'])}")
    lines += [f"  {kind}: {share(part)}" for kind, part in summary["false_alarms_by_kind"].items()]
    lines.append(f"cases marked unknown: {len(summary['unknown'])} {summary['unknown']}")
    lines.append(f"checks that failed: {len(failures)}")
    lines += [f"  {failure}" for failure in failures]
    lines.append("wrong cases:")
    for j in judged:
        if j["status"] in ("missed", "false alarm"):
            reported = "; ".join(j["findings"]) or "nothing reported"
            lines.append(f"  {j['id']} ({j['status']}): {reported}")
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--cases", type=Path, default=Path("benchmarks/planted.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("results/planted.json"))
    parser.add_argument(
        "--python",
        type=Path,
        default=Path(sys.executable),
        help="the Python whose packages the cases use (default: this one)",
    )
    parser.add_argument("--batch", type=int, default=25, help="cases per temporary repository")
    parser.add_argument("--offline", action="store_true", help="pass --offline to codecheck")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    source = codecheck_source(Path.cwd())
    cases = read_jsonl(args.cases)
    started = datetime.now(UTC)
    reports = run_cases(cases, args.python, args.batch, args.offline)
    merged = {
        "findings": [f for r in reports for f in r["findings"]],
        "unknowns": [u for r in reports for u in r["unknowns"]],
    }
    failures = [f"{name}: {text}" for r in reports for name, text in r["failures"].items()]
    judged = [judge(case, merged) for case in cases]
    summary = summarise(cases, judged)
    print(format_summary(summary, judged, failures))
    result = {
        "summary": summary,
        "failures": failures,
        "cases": judged,
        "cases_file": str(args.cases),
        "versions": versions(),
        "date": started.isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "codecheck_source": str(source),
        "offline": args.offline,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
