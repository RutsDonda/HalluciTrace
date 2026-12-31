"""Turn a Git change into Python files and the line numbers that were added or edited."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
ESCAPE = re.compile(rb"\\([0-7]{3}|.)")
ESCAPES = {
    b"a": b"\a",
    b"b": b"\b",
    b"t": b"\t",
    b"n": b"\n",
    b"v": b"\v",
    b"f": b"\f",
    b"r": b"\r",
    b'"': b'"',
    b"\\": b"\\",
}


class GitError(RuntimeError):
    """Git could not answer, for example because the base does not exist."""


@dataclass(frozen=True)
class ChangedFile:
    """A Python file and the lines (from 1) that were added or edited in its new version."""

    path: str
    lines: frozenset[int]


def changed_files(repo: Path, base: str = "HEAD") -> list[ChangedFile]:
    """Compare the working tree with `base`. Deleted files and pure deletions are left out."""
    if not base or base.startswith("-"):
        raise ValueError(f"base must be a Git revision, not an option: {base!r}")
    root = Path(_git(repo, "rev-parse", "--show-toplevel").strip())
    if base == "HEAD" and not _has_commits(root):
        base = _git(root, "hash-object", "-t", "tree", "--stdin").strip()  # the empty tree
    found = _tracked_changes(root, base) | _untracked_files(root)
    files = [ChangedFile(path, frozenset(lines)) for path, lines in found.items() if lines]
    return sorted(files, key=lambda f: f.path)


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    command = ["git", "-C", str(repo), "-c", "core.quotePath=false", *args]
    return subprocess.run(command, input=b"", capture_output=True, check=False)


def _git(repo: Path, *args: str) -> str:
    result = _run(repo, *args)
    if result.returncode != 0:
        raise GitError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout.decode("utf-8", "surrogateescape")


def _has_commits(root: Path) -> bool:
    return _run(root, "rev-parse", "--verify", "--quiet", "HEAD").returncode == 0


def _tracked_changes(root: Path, base: str) -> dict[str, set[int]]:
    # Fixed prefixes and --no-textconv keep the output the same whatever the user's Git config says.
    flags = ["--unified=0", "--no-ext-diff", "--no-color", "--no-textconv", "-M"]
    prefixes = ["--src-prefix=a/", "--dst-prefix=b/"]
    return _parse_diff(_git(root, "diff", *flags, *prefixes, base, "--"))


def _parse_diff(text: str) -> dict[str, set[int]]:
    changes: dict[str, set[int]] = {}
    path: str | None = None
    in_header = False
    # Lines inside a hunk start with "+", "-", " " or "\", so they never look like
    # "diff --git" or "@@". "+++" only counts as a file name before the first hunk.
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            path, in_header = None, True
        elif in_header and line.startswith("+++ "):
            path = _new_path(line[4:])
        elif line.startswith("@@"):
            in_header = False
            if path is not None and path.endswith(".py"):
                changes.setdefault(path, set()).update(_hunk_lines(line))
    return changes


def _new_path(name: str) -> str | None:
    name = name.removesuffix("\t")  # Git adds a tab after names that contain a space.
    if name == "/dev/null":
        return None
    return _unquote(name).removeprefix("b/")


def _hunk_lines(header: str) -> range:
    match = HUNK.match(header)
    if match is None:
        raise GitError(f"cannot read hunk header {header!r}")
    start = int(match[1])
    count = 1 if match[2] is None else int(match[2])
    return range(start, start + count)


def _unquote(name: str) -> str:
    """Undo Git's C-style quoting of unusual names, such as "tab\\there.py"."""
    if len(name) < 2 or not (name.startswith('"') and name.endswith('"')):
        return name
    raw = name[1:-1].encode("utf-8", "surrogateescape")
    return ESCAPE.sub(_unescape, raw).decode("utf-8", "surrogateescape")


def _unescape(match: re.Match[bytes]) -> bytes:
    code = match[1]
    return bytes([int(code, 8)]) if len(code) == 3 else ESCAPES.get(code, code)


def _untracked_files(root: Path) -> dict[str, set[int]]:
    # -z gives raw names separated by NUL, so spaces and quotes need no unquoting.
    names = _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return {name: _all_lines(root / name) for name in names if name.endswith(".py")}


def _all_lines(path: Path) -> set[int]:
    data = path.read_bytes()
    count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return set(range(1, count + 1))
