"""Check that the packages a change imports or requires exist, using installed metadata and PyPI."""

import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from http.client import HTTPException
from importlib.metadata import distributions
from importlib.resources import files
from pathlib import Path, PurePosixPath

from codecheck import __version__
from codecheck.changed import Import
from codecheck.finding import CheckResult, Finding, Severity

CHECK = "packages"
PYPI = "https://pypi.org/pypi/{}/json"
USER_AGENT = f"codecheck/{__version__} (checks that imported packages exist)"
TIMEOUT = 5
NEW = timedelta(days=90)
FRESH = {200: timedelta(hours=24), 404: timedelta(hours=1)}  # other statuses are not stored
SITE_PATTERNS = (
    "Lib/site-packages",
    "lib/python3*/site-packages",
    "lib/python3*/dist-packages",
    "lib/python3/dist-packages",
    "lib64/python3*/site-packages",
)
MODULE_ENDINGS = ("py", "pyd", "so")
CAVEAT = (
    " This is a warning, not proof: the module may come from a package with a different name"
    " that codecheck does not know, as pywt comes from PyWavelets."
)
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
# What may follow a name in a requirement: extras, a version, markers, or nothing.
AFTER_NAME = re.compile(r"\s*(?:$|[\[(<>=!~;])")
COMMENT = re.compile(r"(?:^|\s)#.*")
ARCHIVES = (".whl", ".tar.gz", ".zip")
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')

Fetch = Callable[[str], tuple[int, bytes]]  # raises OSError or HTTPException when no answer
Clock = Callable[[], datetime]


class Unanswered(Exception):
    """PyPI gave no usable answer, so the package is unknown, never invented."""


@dataclass(frozen=True)
class TopPackages:
    names: frozenset[str]
    last_update: str


@dataclass(frozen=True)
class Answer:
    """What PyPI said about one package: 200 (exists) or 404 (does not)."""

    status: int
    has_files: bool
    first_upload: datetime | None
    fetched: datetime
    cached: bool = False


@dataclass(frozen=True)
class Need:
    """A package that one line needs. `where` finishes the message.

    `subject` is the name as the line writes it: the imported module, or the requirement.
    `proven` is False when `package` is only the import name. A module can come from a
    project with another name, so PyPI's answer for the import name proves nothing.
    """

    file: str
    line: int
    package: str
    subject: str
    where: str
    proven: bool = True


def normalise(name: str) -> str:
    """PyPI's form of a name: lower case, with each run of - _ . turned into one -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def utc_now() -> datetime:
    return datetime.now(UTC)


def http_get(url: str) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def user_cache_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "codecheck"


def load_top_packages() -> TopPackages:
    """The saved copy of hugovk's top-pypi-packages list, with the date it was made."""
    data = json.loads(_resource("top_packages.json"))
    names = frozenset(normalise(row["project"]) for row in data["rows"])
    return TopPackages(names, data["last_update"])


@cache
def load_import_names() -> dict[str, str]:
    """Import names whose package has another name, such as cv2 -> opencv-python."""
    return json.loads(_resource("import_names.json"))["names"]


def _resource(name: str) -> str:
    return (files("codecheck") / "resources" / name).read_text(encoding="utf-8")


class PyPI:
    """Asks PyPI about packages and keeps the answers on disk and for this run."""

    def __init__(
        self,
        cache: Path | None = None,
        top: TopPackages | None = None,
        fetch: Fetch = http_get,
        now: Clock = utc_now,
    ) -> None:
        self.cache = cache if cache is not None else user_cache_dir() / "pypi"
        self.top = top if top is not None else load_top_packages()
        self.fetch = fetch
        self.now = now
        # Failures are kept for this run only, so one dead network costs one timeout.
        self.seen: dict[str, Answer | Unanswered] = {}

    def ask(self, name: str) -> Answer:
        """Answer for a normalised name. Raises Unanswered when PyPI could not say."""
        if name not in self.seen:
            try:
                self.seen[name] = self._cached(name) or self._fetch(name)
            except Unanswered as error:
                self.seen[name] = error
        answer = self.seen[name]
        if isinstance(answer, Unanswered):
            raise answer
        return answer

    def _path(self, name: str) -> Path:
        # The prefix keeps names like "con" or "nul" from being Windows device names.
        return self.cache / f"pypi-{name}.json"

    def _cached(self, name: str) -> Answer | None:
        try:
            data = json.loads(self._path(name).read_text(encoding="utf-8"))
            first = data["first_upload"]
            answer = Answer(
                status=data["status"],
                has_files=data["has_files"],
                first_upload=None if first is None else _parse_time(first),
                fetched=_parse_time(data["fetched"]),
                cached=True,
            )
            fresh = FRESH[answer.status]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        age = self.now() - answer.fetched
        return answer if timedelta(0) <= age < fresh else None

    def _fetch(self, name: str) -> Answer:
        url = PYPI.format(name)
        try:
            status, body = self.fetch(url)
        except (OSError, HTTPException) as error:
            raise Unanswered(f"no answer from {url}: {error}") from error
        if status == 404:
            answer = Answer(404, False, None, self.now())
        elif status == 200:
            answer = _summarise(body, self.now())
        else:
            raise Unanswered(f"{url} returned {status}")
        self._store(name, answer)
        return answer

    def _store(self, name: str, answer: Answer) -> None:
        first = answer.first_upload
        data = {
            "status": answer.status,
            "has_files": answer.has_files,
            "first_upload": None if first is None else first.isoformat(),
            "fetched": answer.fetched.isoformat(),
        }
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            self._path(name).write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass  # The cache only saves time; the answer is still right without it.


def _summarise(body: bytes, fetched: datetime) -> Answer:
    """Keep only what the checks need from a 200 answer. "downloads" is always -1, so unused."""
    try:
        releases = json.loads(body)["releases"]
        times = [_parse_time(f["upload_time_iso_8601"]) for fs in releases.values() for f in fs]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Unanswered(f"cannot read the PyPI answer: {error!r}") from error
    return Answer(200, bool(times), min(times, default=None), fetched)


def _parse_time(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"time without a time zone: {text!r}")
    return moment


def check_imports(
    file: str, imports: Iterable[Import], repo: Path, python: Path, pypi: PyPI
) -> CheckResult:
    """Check that each import comes from somewhere real. `python` is the project's interpreter."""
    sites = site_packages(python) if python.is_file() else ()
    if not sites:
        return CheckResult(failure=f"cannot find the installed packages of the Python at {python}")
    here = (repo / file.replace("\\", "/")).parent
    folders = (repo, repo / "src", here, *sites, *pth_folders(sites))
    installed = installed_modules(sites)
    needs = [_need(file, item) for item in imports if not _is_real(item, folders, installed)]
    return _check(needs, pypi)


def _is_real(item: Import, folders: Iterable[Path], installed: AbstractSet[str]) -> bool:
    top = item.module.split(".")[0]
    return (
        item.relative
        or top in sys.stdlib_module_names
        or top in installed
        or any(_has_module(folder, top) for folder in folders)
    )


def _need(file: str, item: Import) -> Need:
    top = item.module.split(".")[0]
    package = load_import_names().get(top)
    where = f"(needed by module {item.module!r}, which is not installed or in the repository)"
    return Need(file, item.line, package or top, item.module, where, package is not None)


def site_packages(python: Path) -> tuple[Path, ...]:
    """Find the interpreter's site-packages folders from its path alone, without running it."""
    found: dict[Path, None] = {}  # a dict keeps the order and drops repeats
    for prefix in _prefixes(python.absolute()):
        for pattern in SITE_PATTERNS:
            for folder in sorted(prefix.glob(pattern)):
                if folder.is_dir():
                    found[folder] = None
    return tuple(found)


def _prefixes(python: Path) -> list[Path]:
    """python.exe sits in the prefix on Windows; bin/ and Scripts/ sit one level below it."""
    prefixes = [python.parent, python.parent.parent]
    home = _system_home(python.parent.parent / "pyvenv.cfg")
    if home is not None:
        prefixes += [home, home.parent]
    return prefixes


def _system_home(cfg: Path) -> Path | None:
    """The base Python's folder, when a virtual environment may also use its packages."""
    try:
        lines = cfg.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    settings = dict(_setting(line) for line in lines if "=" in line)
    if settings.get("include-system-site-packages", "").lower() != "true":
        return None
    home = settings.get("home")
    return Path(home) if home else None


def _setting(line: str) -> tuple[str, str]:
    key, _, value = line.partition("=")
    return key.strip().lower(), value.strip()


def pth_folders(sites: Iterable[Path]) -> list[Path]:
    """Folders that .pth files add to the path, as Python's site module reads them.

    Lines starting with "import" are code that site would run; they are skipped, never run.
    """
    folders = []
    for site in sites:
        for pth in sorted(site.glob("*.pth")):
            try:
                lines = pth.read_text(encoding="utf-8-sig").splitlines()
            except (OSError, ValueError):
                continue
            folders += [site / line.rstrip() for line in lines if _is_folder_line(line)]
    return folders


def _is_folder_line(line: str) -> bool:
    return bool(line.strip()) and not line.startswith(("#", "import ", "import\t"))


@cache
def installed_modules(sites: tuple[Path, ...]) -> frozenset[str]:
    """Import names listed in the top_level.txt metadata of installed distributions.

    This finds editable installs whose code lives outside site-packages. Code that is inside
    site-packages is found by looking at its files, which also covers wheels without the file.
    """
    names: set[str] = set()
    for dist in distributions(path=[str(site) for site in sites]):
        names.update((dist.read_text("top_level.txt") or "").split())
    return frozenset(names)


def _has_module(folder: Path, name: str) -> bool:
    """True when `folder` holds a package or module that `import name` would find there."""
    try:
        entries = os.scandir(folder)
    except OSError:
        return False
    with entries:
        return any(_provides(entry, name) for entry in entries)


def _provides(entry: os.DirEntry[str], name: str) -> bool:
    # Compare names exactly: Windows folders ignore case, but Python's imports do not.
    if entry.name == name:
        return entry.is_dir()
    stem, _, rest = entry.name.partition(".")
    return stem == name and rest.split(".")[-1] in MODULE_ENDINGS and entry.is_file()


def check_requirements(file: str, text: str, lines: AbstractSet[int], pypi: PyPI) -> CheckResult:
    """Check package names on the added `lines` of requirements.txt or pyproject.toml.

    These are package names already, so they go straight to PyPI, even if installed.
    """
    try:
        found = list(_added_requirements(file, text, lines))
    except tomllib.TOMLDecodeError as error:
        return CheckResult(unknowns=(f"{file}: cannot read it as TOML: {error}",))
    where = f"(listed in {file})"
    return _check([Need(file, line, name, name, where) for line, name in found], pypi)


def _added_requirements(file: str, text: str, lines: AbstractSet[int]) -> Iterator[tuple[int, str]]:
    if PurePosixPath(file.replace("\\", "/")).name == "pyproject.toml":
        yield from _pyproject_requirements(text, lines)
        return
    for number, line in enumerate(text.splitlines(), start=1):
        name = _requirement_name(line) if number in lines else None
        if name is not None:
            yield number, name


def _requirement_name(line: str) -> str | None:
    """The package name in one requirement, or None for options, paths, links and comments."""
    text = COMMENT.sub("", line).strip()
    if text.startswith("-") or text.endswith(ARCHIVES):
        return None
    match = NAME.match(text)
    if match is None or not AFTER_NAME.match(text, match.end()):
        return None  # Covers "name @ url" too: that package does not come from PyPI.
    return match[0]


def _pyproject_requirements(text: str, lines: AbstractSet[int]) -> Iterator[tuple[int, str]]:
    """Requirements whose quoted text sits on an added line. tomllib gives no line numbers."""
    data = tomllib.loads(text)
    wanted = _dependency_strings(data)
    own = normalise(str(data.get("project", {}).get("name", "")))
    for number, line in enumerate(text.splitlines(), start=1):
        if number not in lines:
            continue
        for match in QUOTED.finditer(line):
            value = match[1] if match[1] is not None else match[2]
            name = _requirement_name(value) if value in wanted else None
            if name is not None and normalise(name) != own:  # "demo[dev]" in demo itself
                yield number, name


def _dependency_strings(data: dict[str, object]) -> set[str]:
    project = _table(data.get("project"))
    groups = [
        project.get("dependencies"),
        _table(data.get("build-system")).get("requires"),
        *_table(project.get("optional-dependencies")).values(),
        *_table(data.get("dependency-groups")).values(),
    ]
    found: set[str] = set()
    for group in groups:
        if isinstance(group, list):
            found.update(item for item in group if isinstance(item, str))
    return found


def _table(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _check(needs: Iterable[Need], pypi: PyPI) -> CheckResult:
    findings: list[Finding] = []
    unknowns: list[str] = []
    for need in needs:
        result = _judge(need, pypi)
        if isinstance(result, Finding):
            findings.append(result)
        elif result is not None:
            unknowns.append(result)
    return CheckResult(tuple(findings), tuple(unknowns))


def _judge(need: Need, pypi: PyPI) -> Finding | str | None:
    """A finding, an unknown (as text), or None when the package is real."""
    name = normalise(need.package)
    try:
        answer = pypi.ask(name)
    except Unanswered as error:
        return f"{need.file}:{need.line}: cannot check package {need.package!r} on PyPI: {error}"
    said = f"GET {PYPI.format(name)} returned {answer.status}"
    if answer.cached:
        said += f" (answer cached at {answer.fetched.isoformat(timespec='seconds')})"
    subject = f"Package {need.package!r} {need.where}"
    if answer.status == 404:
        return _missing(need, "unknown-package", f"{subject} does not exist on PyPI.", said)
    if not answer.has_files:
        message = f"{subject} is on PyPI, but no release has any files, so it cannot be installed."
        return _missing(need, "empty-package", message, f"{said}; no release has files")
    return _new_package(need, name, answer, said, pypi)


def _missing(need: Need, rule: str, message: str, proof: str) -> Finding:
    """An error when the name is a PyPI name; otherwise the answer proves nothing, so a warning."""
    if need.proven:
        return _finding(need, rule, "error", message, proof)
    return _finding(need, rule, "warning", message + CAVEAT, proof)


def _new_package(need: Need, name: str, answer: Answer, said: str, pypi: PyPI) -> Finding | None:
    now = pypi.now()
    first = answer.first_upload
    if first is None or now - first >= NEW or name in pypi.top.names:
        return None
    days = (now - first).days
    message = (
        f"Package {need.package!r} {need.where} was first uploaded to PyPI {days} days ago "
        "and is not among the most downloaded packages. Check that it is the package you meant."
    )
    proof = (
        f"{said}; earliest upload_time_iso_8601 is {first.isoformat()}, {days} days before "
        f"{now.date()}; {name!r} is not among the {len(pypi.top.names)} packages in "
        f"top-pypi-packages (last_update {pypi.top.last_update})"
    )
    return _finding(need, "new-package", "warning", message, proof)


def _finding(need: Need, rule: str, severity: Severity, message: str, proof: str) -> Finding:
    return Finding(
        need.file, need.line, need.line, CHECK, rule, severity, message, proof, None, need.subject
    )
