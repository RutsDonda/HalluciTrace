import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from typing import Self

import pytest

from codecheck import packages
from codecheck.changed import Import
from codecheck.finding import CheckResult
from codecheck.packages import (
    PyPI,
    TopPackages,
    Unanswered,
    check_imports,
    check_requirements,
    http_get,
    load_import_names,
    load_top_packages,
    normalise,
    user_cache_dir,
)

# pyyaml.json is the real PyPI answer for PyYAML, cut down to three releases.
# empty.json is made by hand: a project whose releases have no files.
SAVED = Path(__file__).parent / "fixtures" / "pypi"
REAL = (200, (SAVED / "pyyaml.json").read_bytes())
EMPTY = (200, (SAVED / "empty.json").read_bytes())
MISSING = (404, b"")
FIRST_UPLOAD = datetime(2011, 7, 1, 22, 59, 26, 759009, tzinfo=UTC)  # earliest file in pyyaml.json
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
TOP = TopPackages(frozenset({"requests"}), "2026-12-01 06:58:41")
CAVEAT = "different name"

Reply = tuple[int, bytes] | Exception


def url(name: str) -> str:
    return f"https://pypi.org/pypi/{name}/json"


class FakeFetch:
    """Stands in for the network. Asking for an address it was not given fails the test."""

    def __init__(self, replies: dict[str, Reply]) -> None:
        self.replies = replies
        self.calls: list[str] = []

    def __call__(self, address: str) -> tuple[int, bytes]:
        self.calls.append(address)
        reply = self.replies[address]
        if isinstance(reply, Exception):
            raise reply
        return reply


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def make_pypi(
    tmp_path: Path, replies: dict[str, Reply], now: datetime = NOW, top: TopPackages = TOP
) -> tuple[PyPI, FakeFetch]:
    fetch = FakeFetch(replies)
    return PyPI(cache=tmp_path / "cache", top=top, fetch=fetch, now=Clock(now)), fetch


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def windows_venv(root: Path) -> tuple[Path, Path]:
    """Return (python, site-packages) laid out like a Windows virtual environment."""
    site = root / "Lib" / "site-packages"
    site.mkdir(parents=True)
    return write(root / "Scripts" / "python.exe"), site


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


@pytest.fixture
def python(tmp_path: Path) -> Path:
    return windows_venv(tmp_path / "venv")[0]


def test_normalise_follows_pypi() -> None:
    assert normalise("Foo.Bar_baz--Qux") == "foo-bar-baz-qux"
    assert normalise("PyYAML") == "pyyaml"
    assert normalise("ruamel.yaml") == "ruamel-yaml"


def test_relative_standard_library_and_repository_imports_are_real(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    write(repo / "mypkg" / "__init__.py")
    write(repo / "src" / "srcpkg" / "__init__.py")
    write(repo / "single.py")
    write(repo / "tools" / "helper.py")
    imports = [
        Import(".", 1, True),
        Import("..sibling", 2, True),
        Import("os.path", 3, False),
        Import("__future__", 4, False),
        Import("mypkg.sub", 5, False),
        Import("srcpkg", 6, False),
        Import("single", 7, False),
        Import("helper", 8, False),  # next to the file being checked
    ]
    pypi, fetch = make_pypi(tmp_path, {})
    assert check_imports("tools/run.py", imports, repo, python, pypi) == CheckResult()
    assert fetch.calls == []


def test_a_file_with_a_similar_name_is_not_a_module(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    write(repo / "fakelib.txt")
    write(repo / "fakelib.copy")
    pypi, _ = make_pypi(tmp_path, {url("fakelib"): MISSING})
    result = check_imports("app.py", [Import("fakelib", 1, False)], repo, python, pypi)
    assert [f.rule for f in result.findings] == ["unknown-package"]


def test_installed_packages_are_real(tmp_path: Path, repo: Path) -> None:
    python, site = windows_venv(tmp_path / "venv")
    # An editable install: top_level.txt names the import, the code lives elsewhere.
    write(site / "foo_dist-1.0.dist-info" / "METADATA", "Name: foo-dist\nVersion: 1.0\n")
    write(site / "foo_dist-1.0.dist-info" / "top_level.txt", "foo\n")
    # A .pth file adds a folder; its "import" line is code and is never run.
    write(tmp_path / "elsewhere" / "bar" / "__init__.py")
    pth = f"# comment\n{tmp_path / 'elsewhere'}\nimport os; os.mkdir('ran')\n"
    write(site / "local.pth", pth)
    # Packages, modules and extension modules in site-packages itself, with or without metadata.
    write(site / "baz.py")
    write(site / "qux.cp312-win_amd64.pyd")
    write(site / "quux" / "__init__.py")
    imports = [Import(name, 1, False) for name in ("foo", "bar.core", "baz", "qux", "quux")]
    pypi, fetch = make_pypi(tmp_path, {})
    assert check_imports("app.py", imports, repo, python, pypi) == CheckResult()
    assert fetch.calls == []
    assert not Path("ran").exists()


def test_posix_virtual_environment_layout(tmp_path: Path, repo: Path) -> None:
    python = write(tmp_path / "venv" / "bin" / "python")
    write(tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "foo.py")
    pypi, _ = make_pypi(tmp_path, {})
    assert check_imports("app.py", [Import("foo", 1, False)], repo, python, pypi) == CheckResult()


@pytest.mark.parametrize(("include", "expected_calls"), [("true", 0), ("false", 1)])
def test_system_site_packages_count_only_when_pyvenv_cfg_says_so(
    tmp_path: Path, repo: Path, include: str, expected_calls: int
) -> None:
    base_python, base_site = windows_venv(tmp_path / "base")
    write(base_site / "sysmod.py")
    python, _ = windows_venv(tmp_path / "venv")
    cfg = f"home = {base_python.parent}\ninclude-system-site-packages = {include}\n"
    write(tmp_path / "venv" / "pyvenv.cfg", cfg)
    pypi, fetch = make_pypi(tmp_path, {url("sysmod"): REAL})
    check_imports("app.py", [Import("sysmod", 1, False)], repo, python, pypi)
    assert len(fetch.calls) == expected_calls


def test_without_the_projects_python_the_check_fails_instead_of_guessing(
    tmp_path: Path, repo: Path
) -> None:
    pypi, fetch = make_pypi(tmp_path, {})
    missing = tmp_path / "nowhere" / "python.exe"
    result = check_imports("app.py", [Import("fakelib", 1, False)], repo, missing, pypi)
    assert result.findings == ()
    assert result.failure is not None and "python.exe" in result.failure
    assert fetch.calls == []


def test_known_import_name_is_checked_under_its_package_name(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    pypi, fetch = make_pypi(tmp_path, {url("pyyaml"): REAL})
    result = check_imports("app.py", [Import("yaml", 1, False)], repo, python, pypi)
    assert result == CheckResult()
    assert fetch.calls == [url("pyyaml")]


def test_unknown_import_name_is_a_warning_with_address_and_status_as_proof(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    pypi, fetch = make_pypi(tmp_path, {url("fakelib"): MISSING})
    imports = [Import("fakelib.core", 3, False), Import("fakelib", 9, False)]
    result = check_imports("src\\app.py", imports, repo, python, pypi)
    assert [(f.file, f.line, f.end_line) for f in result.findings] == [
        ("src/app.py", 3, 3),
        ("src/app.py", 9, 9),
    ]
    finding = result.findings[0]
    assert finding.check == "packages"
    # A 404 for an import name proves nothing: pywt, for one, comes from PyWavelets.
    assert (finding.rule, finding.severity) == ("unknown-package", "warning")
    assert url("fakelib") in finding.proof and "404" in finding.proof
    assert "'fakelib'" in finding.message and CAVEAT in finding.message
    # The subject is the module as written, the name Ruff and Pyright also quote.
    assert [f.subject for f in result.findings] == ["fakelib.core", "fakelib"]
    assert result.unknowns == ()
    assert fetch.calls == [url("fakelib")]  # asked once for both imports


def test_known_import_name_with_404_is_an_error_without_caveat(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    pypi, _ = make_pypi(tmp_path, {url("opencv-python"): MISSING})
    result = check_imports("app.py", [Import("cv2", 1, False)], repo, python, pypi)
    (finding,) = result.findings
    assert finding.severity == "error"
    assert "'opencv-python'" in finding.message and CAVEAT not in finding.message


def test_import_name_with_no_files_is_a_warning(tmp_path: Path, repo: Path, python: Path) -> None:
    # PyPI's "absl" has no files, but `import absl` works: it comes from absl-py.
    pypi, _ = make_pypi(tmp_path, {url("fakelib"): EMPTY})
    result = check_imports("app.py", [Import("fakelib", 1, False)], repo, python, pypi)
    (finding,) = result.findings
    assert (finding.rule, finding.severity) == ("empty-package", "warning")
    assert url("fakelib") in finding.proof and "200" in finding.proof
    assert CAVEAT in finding.message


def test_required_package_with_no_files_is_an_error(tmp_path: Path) -> None:
    pypi, _ = make_pypi(tmp_path, {url("fakelib"): EMPTY})
    result = check_requirements("requirements.txt", "fakelib\n", {1}, pypi)
    (finding,) = result.findings
    assert (finding.rule, finding.severity) == ("empty-package", "error")
    assert CAVEAT not in finding.message


def test_new_package_outside_the_top_list_is_a_warning(
    tmp_path: Path, repo: Path, python: Path
) -> None:
    now = FIRST_UPLOAD + timedelta(days=89)
    pypi, _ = make_pypi(tmp_path, {url("pyyaml"): REAL}, now=now)
    result = check_imports("app.py", [Import("yaml", 4, False)], repo, python, pypi)
    (finding,) = result.findings
    assert (finding.rule, finding.severity, finding.line) == ("new-package", "warning", 4)
    assert "2011-07-01T22:59:26" in finding.proof and TOP.last_update in finding.proof


@pytest.mark.parametrize(
    ("days", "top"),
    [(90, TOP), (89, TopPackages(frozenset({"pyyaml"}), TOP.last_update))],
    ids=["old enough", "in the top list"],
)
def test_old_or_popular_packages_are_not_new(
    tmp_path: Path, repo: Path, python: Path, days: int, top: TopPackages
) -> None:
    now = FIRST_UPLOAD + timedelta(days=days)
    pypi, _ = make_pypi(tmp_path, {url("pyyaml"): REAL}, now=now, top=top)
    assert check_imports("app.py", [Import("yaml", 1, False)], repo, python, pypi) == CheckResult()


@pytest.mark.parametrize(
    "reply",
    [
        (500, b""),
        (429, b""),
        TimeoutError("timed out"),
        urllib.error.URLError("no network"),
        (200, b"<html>not json</html>"),
        (200, b'{"info": {}}'),
        (200, b'{"releases": {"1.0": [{"filename": "x.whl"}]}}'),
    ],
    ids=["500", "429", "timeout", "no network", "not json", "no releases", "no upload time"],
)
def test_pypi_problems_are_unknown_never_bugs(
    tmp_path: Path, repo: Path, python: Path, reply: Reply
) -> None:
    pypi, fetch = make_pypi(tmp_path, {url("fakelib"): reply})
    imports = [Import("fakelib", 2, False), Import("fakelib", 5, False)]
    result = check_imports("app.py", imports, repo, python, pypi)
    assert result.findings == ()
    assert len(result.unknowns) == 2
    assert result.unknowns[0].startswith("app.py:2:") and "fakelib" in result.unknowns[0]
    assert fetch.calls == [url("fakelib")]  # a failure is not retried within one run


def test_answers_are_cached_for_24_hours_after_200(tmp_path: Path) -> None:
    first, _ = make_pypi(tmp_path, {url("pyyaml"): REAL})
    assert first.ask("pyyaml").status == 200
    later, fetch = make_pypi(tmp_path, {}, now=NOW + timedelta(hours=23))
    answer = later.ask("pyyaml")
    assert (answer.status, answer.cached, answer.first_upload) == (200, True, FIRST_UPLOAD)
    assert fetch.calls == []
    expired, fetch = make_pypi(tmp_path, {url("pyyaml"): REAL}, now=NOW + timedelta(hours=25))
    assert expired.ask("pyyaml").cached is False
    assert fetch.calls == [url("pyyaml")]


def test_answers_are_cached_for_1_hour_after_404(tmp_path: Path) -> None:
    first, _ = make_pypi(tmp_path, {url("fakelib"): MISSING})
    first.ask("fakelib")
    later, fetch = make_pypi(tmp_path, {}, now=NOW + timedelta(minutes=59))
    assert later.ask("fakelib").status == 404
    assert fetch.calls == []
    expired, fetch = make_pypi(tmp_path, {url("fakelib"): MISSING}, now=NOW + timedelta(minutes=61))
    expired.ask("fakelib")
    assert fetch.calls == [url("fakelib")]


def test_cached_answer_says_so_in_the_proof(tmp_path: Path, repo: Path, python: Path) -> None:
    make_pypi(tmp_path, {url("fakelib"): MISSING})[0].ask("fakelib")
    pypi, _ = make_pypi(tmp_path, {}, now=NOW + timedelta(minutes=5))
    result = check_imports("app.py", [Import("fakelib", 1, False)], repo, python, pypi)
    assert "cached" in result.findings[0].proof


def test_errors_are_never_cached(tmp_path: Path) -> None:
    first, _ = make_pypi(tmp_path, {url("fakelib"): (503, b"")})
    with pytest.raises(Unanswered):
        first.ask("fakelib")
    later, fetch = make_pypi(tmp_path, {url("fakelib"): MISSING})
    assert later.ask("fakelib").status == 404
    assert fetch.calls == [url("fakelib")]


def test_a_broken_cache_file_is_ignored(tmp_path: Path) -> None:
    first, _ = make_pypi(tmp_path, {url("fakelib"): MISSING})
    first.ask("fakelib")
    for path in (tmp_path / "cache").iterdir():
        path.write_text("{not json", encoding="utf-8")
    later, fetch = make_pypi(tmp_path, {url("fakelib"): MISSING})
    assert later.ask("fakelib").status == 404
    assert fetch.calls == [url("fakelib")]


REQUIREMENTS = """\
requests>=2.0  # http
fakelib[extra]==1.0 ; python_version > "3.8"
-r other.txt
--index-url https://example.com/simple
git+https://github.com/example/thing.git
./vendor/local-package
thing @ https://example.com/thing-1.0.tar.gz
thing-1.0-py3-none-any.whl
# a comment
oldfake==1.0
"""


def test_requirements_check_only_added_lines_even_if_installed(tmp_path: Path) -> None:
    pypi, fetch = make_pypi(tmp_path, {url("requests"): REAL, url("fakelib"): MISSING})
    result = check_requirements("requirements.txt", REQUIREMENTS, set(range(1, 10)), pypi)
    (finding,) = result.findings
    assert (finding.rule, finding.line, finding.file) == ("unknown-package", 2, "requirements.txt")
    assert finding.severity == "error"  # a requirement is a PyPI name, so a 404 is proof
    assert finding.subject == "fakelib"
    assert CAVEAT not in finding.message
    assert fetch.calls == [url("requests"), url("fakelib")]  # line 10 did not change


PYPROJECT = """\
[build-system]
requires = ["setuptools>=69"]

[project]
name = "demo"
description = "Uses \\"fakelib\\" and more"
dependencies = [
    "requests>=2",
    "fakelib",
]

[project.optional-dependencies]
all = ["demo[dev]"]

[dependency-groups]
dev = ["pytest", {include-group = "docs"}]
docs = []
"""


def test_pyproject_dependencies_on_added_lines(tmp_path: Path) -> None:
    replies: dict[str, Reply] = {url(n): REAL for n in ("setuptools", "requests", "pytest")}
    pypi, fetch = make_pypi(tmp_path, {**replies, url("fakelib"): MISSING})
    lines = set(range(1, PYPROJECT.count("\n") + 1))
    result = check_requirements("pyproject.toml", PYPROJECT, lines, pypi)
    (finding,) = result.findings
    assert (finding.rule, finding.line) == ("unknown-package", 9)
    # The project naming itself ("demo[dev]") is not looked up.
    assert fetch.calls == [url(n) for n in ("setuptools", "requests", "fakelib", "pytest")]


def test_pyproject_that_is_not_valid_toml_is_unknown(tmp_path: Path) -> None:
    pypi, fetch = make_pypi(tmp_path, {})
    result = check_requirements("pyproject.toml", "[project\nname = ", {1, 2}, pypi)
    assert result.findings == ()
    assert len(result.unknowns) == 1 and "pyproject.toml" in result.unknowns[0]
    assert fetch.calls == []


class FakeResponse:
    status = 200

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def read(self) -> bytes:
        return b"{}"


def test_http_get_names_the_project_and_waits_5_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        seen.update(agent=request.get_header("User-agent"), timeout=timeout, url=request.full_url)
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert http_get(url("requests")) == (200, b"{}")
    assert seen["url"] == url("requests") and seen["timeout"] == 5
    assert str(seen["agent"]).startswith("codecheck/")


def test_http_get_returns_error_statuses(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert http_get(url("fakelib")) == (404, b"")


def test_bundled_import_names() -> None:
    names = load_import_names()
    assert names["cv2"] == "opencv-python"
    assert names["yaml"] == "PyYAML"
    assert names["PIL"] == "Pillow"
    assert names["sklearn"] == "scikit-learn"
    assert names["bs4"] == "beautifulsoup4"
    assert all(name.isidentifier() for name in names)


def test_bundled_top_packages_keep_their_date() -> None:
    top = load_top_packages()
    assert top.last_update == "2026-12-01 06:58:41"
    assert len(top.names) == 15000
    assert {"boto3", "requests", "typing-extensions"} <= top.names


def test_user_cache_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(packages.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert user_cache_dir() == tmp_path / "codecheck"
    monkeypatch.setattr(packages.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert user_cache_dir() == tmp_path / "local" / "codecheck"


def test_pypi_answers_go_to_the_user_cache_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packages, "user_cache_dir", lambda: Path("somewhere"))
    assert PyPI(top=TOP).cache == Path("somewhere") / "pypi"
