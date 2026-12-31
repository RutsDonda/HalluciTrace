"""Turn a Git change into Python and dependency files and the lines that were added or edited."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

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
    """A Python or dependency file and what changed in its new version. Lines start at 1.

    `lines` holds added or edited lines. `deleted_after` holds the new line number after
    which lines were removed with nothing added in their place; 0 means the top of the file.
    """

    path: str
    lines: frozenset[int]
    deleted_after: frozenset[int] = frozenset()


Changes = dict[str, tuple[set[int], set[int]]]  # path -> (lines, deleted_after)


def changed_files(repo: Path, base: str = "HEAD") -> list[ChangedFile]:
    """Compare the working tree with `base`. Deleted files and pure renames are left out."""
    if not base or base.startswith("-"):
        raise ValueError(f"base must be a Git revision, not an option: {base!r}")
    root = repository_root(repo)
    if base == "HEAD" and not _has_commits(root):
        base = _git(root, "hash-object", "-t", "tree", "--stdin").strip()  # the empty tree
    found = _tracked_changes(root, base) | _untracked_files(root)
    files = [
        ChangedFile(path, frozenset(lines), frozenset(deleted))
        for path, (lines, deleted) in found.items()
        if (lines or deleted) and _inside(root, path)
    ]
    return sorted(files, key=lambda f: f.path)


def repository_root(repo: Path) -> Path:
    """The top folder of the repository that `repo` is in. Changed paths are relative to it."""
    return Path(_git(repo, "rev-parse", "--show-toplevel").strip()).resolve()


def is_dependency_file(path: str) -> bool:
    """requirements.txt, requirements-dev.txt and the like, or pyproject.toml."""
    name = PurePosixPath(path).name
    return name == "pyproject.toml" or (name.startswith("requirements") and name.endswith(".txt"))


def _wanted(path: str) -> bool:
    return path.endswith(".py") or is_dependency_file(path)


SAFE = ("-c", "core.fsmonitor=false", "-c", "core.quotepath=off")
FILTERS = r"^filter\..+\.(clean|process)$"


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    # A repository's own settings can name programs for Git to start. core.fsmonitor=false
    # and the filter settings turn them off here; the diff flags below turn off the others.
    command = ["git", "-C", str(repo), *SAFE, *_no_filters(repo), *args]
    return subprocess.run(command, input=b"", capture_output=True, check=False)


def _no_filters(repo: Path) -> list[str]:
    """Settings that empty every filter driver, which `git diff` runs on working-tree files.

    A driver's command can only come from Git's settings, so reading their names (which starts
    nothing) finds them all. Drivers from the user's own settings, like Git LFS, are emptied too.
    """
    command = ["git", "-C", str(repo), *SAFE, "config", "--name-only", "--get-regexp", FILTERS]
    found = subprocess.run(command, input=b"", capture_output=True, check=False)
    keys = found.stdout.decode("utf-8", "surrogateescape").split()
    drivers = sorted({key.removeprefix("filter.").rpartition(".")[0] for key in keys})
    settings: list[str] = []
    for driver in drivers:
        for key, value in (("clean", ""), ("process", ""), ("required", "false")):
            settings += ["-c", f"filter.{driver}.{key}={value}"]
    return settings


def _git(repo: Path, *args: str) -> str:
    result = _run(repo, *args)
    if result.returncode != 0:
        raise GitError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout.decode("utf-8", "surrogateescape")


def _has_commits(root: Path) -> bool:
    return _run(root, "rev-parse", "--verify", "--quiet", "HEAD").returncode == 0


def _tracked_changes(root: Path, base: str) -> Changes:
    # --no-ext-diff and --no-textconv stop Git starting programs; fixed prefixes keep the
    # format the same whatever the user's settings say.
    flags = ["--unified=0", "--no-ext-diff", "--no-textconv", "--no-color", "-M"]
    prefixes = ["--src-prefix=a/", "--dst-prefix=b/"]
    return _parse_diff(_git(root, "diff", *flags, *prefixes, base, "--"))


def _parse_diff(text: str) -> Changes:
    changes: Changes = {}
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
            if path is not None and _wanted(path):
                lines, deleted = changes.setdefault(path, (set(), set()))
                start, count = _hunk(line)
                if count:
                    lines.update(range(start, start + count))
                else:
                    deleted.add(start)
    return changes


def _new_path(name: str) -> str | None:
    name = name.removesuffix("\t")  # Git adds a tab after names that contain a space.
    if name == "/dev/null":
        return None
    return _unquote(name).removeprefix("b/")


def _hunk(header: str) -> tuple[int, int]:
    """Read "@@ -3,2 +5,4 @@" as (5, 4). A count of 0 means lines were only removed after 5."""
    match = HUNK.match(header)
    if match is None:
        raise GitError(f"cannot read hunk header {header!r}")
    return int(match[1]), 1 if match[2] is None else int(match[2])


def _unquote(name: str) -> str:
    """Undo Git's C-style quoting of unusual names, such as "tab\\there.py"."""
    if len(name) < 2 or not (name.startswith('"') and name.endswith('"')):
        return name
    raw = name[1:-1].encode("utf-8", "surrogateescape")
    return ESCAPE.sub(_unescape, raw).decode("utf-8", "surrogateescape")


def _unescape(match: re.Match[bytes]) -> bytes:
    code = match[1]
    return bytes([int(code, 8)]) if len(code) == 3 else ESCAPES.get(code, code)


def _untracked_files(root: Path) -> Changes:
    # -z gives raw names separated by NUL, so spaces, quotes and Gujarati need no unquoting.
    names = _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    wanted = [name for name in names if _wanted(name) and _inside(root, name)]
    return {name: (_all_lines(root / name), set()) for name in wanted}


def _inside(root: Path, name: str) -> bool:
    """False when `name` is a symbolic link that leads outside the repository."""
    return (root / name).resolve().is_relative_to(root)


def _all_lines(path: Path) -> set[int]:
    data = path.read_bytes()
    count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return set(range(1, count + 1))
