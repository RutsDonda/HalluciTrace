import os
import subprocess
from pathlib import Path

import pytest

from codecheck.diff import ChangedFile, GitError, _unquote, changed_files, repository_root


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def write(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text, encoding="utf-8", newline="\n")


def commit(repo: Path, message: str = "c") -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Ignore the developer's own Git settings so every run sees the same Git.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # The repository sits one folder down, so tmp_path itself is "outside the repository".
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    return root


FIVE = "l1\nl2\nl3\nl4\nl5\n"


def test_edited_and_added_lines(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "l1\nL2\nl3\nl4\nnew\nl5\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({2, 5}))]


def test_unstaged_and_staged_edits_both_count(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl4\nl5\n")
    git(repo, "add", "a.py")
    write(repo, "a.py", "L1\nl2\nl3\nl4\nL5\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({1, 5}))]


def test_untracked_file_counts_every_line(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "new.py", "x = 1\ny = 2\nz = 3")  # no newline at the end
    assert changed_files(repo) == [ChangedFile("new.py", frozenset({1, 2, 3}))]


def test_ignored_and_empty_untracked_files_are_skipped(repo: Path) -> None:
    write(repo, ".gitignore", "skip.py\n")
    commit(repo)
    write(repo, "skip.py", "x = 1\n")
    write(repo, "empty.py", "")
    assert changed_files(repo) == []


def test_staged_new_file_counts_every_line(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "b.py", "x = 1\ny = 2\n")
    git(repo, "add", "b.py")
    assert changed_files(repo) == [ChangedFile("b.py", frozenset({1, 2}))]


def test_deleted_file_is_left_out(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    (repo / "a.py").unlink()
    assert changed_files(repo) == []


@pytest.mark.parametrize(
    ("new_text", "deleted_after"),
    [
        ("l1\nl2\nl4\nl5\n", {2}),  # l3 removed: the gap is after new line 2
        ("l2\nl3\nl4\nl5\n", {0}),  # l1 removed: the gap is before line 1
        ("l1\nl2\nl3\nl4\n", {4}),  # l5 removed: the gap is after the last line
        ("l1\nl3\nl5\n", {1, 2}),  # two separate gaps
    ],
)
def test_deletion_only_reports_where_lines_were_removed(
    repo: Path, new_text: str, deleted_after: set[int]
) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", new_text)
    assert changed_files(repo) == [ChangedFile("a.py", frozenset(), frozenset(deleted_after))]


def test_edit_and_deletion_in_one_file(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl5\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({1}), frozenset({3}))]


def test_replacing_lines_is_an_edit_not_a_deletion(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "l1\nNEW\nl4\nl5\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({2}))]


def test_renamed_and_edited_file_uses_new_name(repo: Path) -> None:
    write(repo, "old.py", FIVE)
    commit(repo)
    git(repo, "mv", "old.py", "new.py")
    write(repo, "new.py", "L1\nl2\nl3\nl4\nl5\n")
    assert changed_files(repo) == [ChangedFile("new.py", frozenset({1}))]


def test_pure_rename_has_no_changed_lines(repo: Path) -> None:
    write(repo, "old.py", FIVE)
    commit(repo)
    git(repo, "mv", "old.py", "new.py")
    assert changed_files(repo) == []


@pytest.mark.parametrize(
    "name", ["my file.py", "dir with space/a b.py", "નમસ્તે.py", "ગુજરાતી/ફાઇલ.py"]
)
def test_unusual_file_names(repo: Path, name: str) -> None:
    (repo / name).parent.mkdir(exist_ok=True)
    write(repo, name, FIVE)
    commit(repo)
    write(repo, name, "l1\nl2\nL3\nl4\nl5\n")
    assert changed_files(repo) == [ChangedFile(name, frozenset({3}))]


@pytest.mark.parametrize("name", ["new file.py", "નવી ફાઇલ.py"])
def test_untracked_file_with_unusual_name(repo: Path, name: str) -> None:
    write(repo, "a.py", "x = 1\n")
    commit(repo)
    write(repo, name, "x = 1\n")
    assert changed_files(repo) == [ChangedFile(name, frozenset({1}))]


def test_deletion_in_gujarati_named_file(repo: Path) -> None:
    write(repo, "નમસ્તે.py", FIVE)
    commit(repo)
    write(repo, "નમસ્તે.py", "l1\nl2\nl3\nl4\n")
    assert changed_files(repo) == [ChangedFile("નમસ્તે.py", frozenset(), frozenset({4}))]


def test_non_python_files_are_skipped(repo: Path) -> None:
    write(repo, "README.md", "a\n")
    commit(repo)
    write(repo, "README.md", "b\n")
    write(repo, "notes.txt", "c\n")
    assert changed_files(repo) == []


def test_dependency_files_are_included(repo: Path) -> None:
    (repo / "sub").mkdir()
    write(repo, "requirements.txt", "requests\n")
    commit(repo)
    write(repo, "requirements.txt", "requests\nnumpy\n")
    write(repo, "requirements-dev.txt", "pytest\n")
    write(repo, "sub/pyproject.toml", "[project]\n")
    assert changed_files(repo) == [
        ChangedFile("requirements-dev.txt", frozenset({1})),
        ChangedFile("requirements.txt", frozenset({2})),
        ChangedFile("sub/pyproject.toml", frozenset({1})),
    ]


def test_repository_root_from_a_subdirectory(repo: Path) -> None:
    (repo / "pkg").mkdir()
    assert repository_root(repo / "pkg") == repo.resolve()


def test_repository_with_no_commits(repo: Path) -> None:
    write(repo, "staged.py", "a = 1\nb = 2\n")
    git(repo, "add", "staged.py")
    write(repo, "loose.py", "c = 3\n")
    assert changed_files(repo) == [
        ChangedFile("loose.py", frozenset({1})),
        ChangedFile("staged.py", frozenset({1, 2})),
    ]


def test_older_base_includes_committed_changes(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl4\nl5\n")
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl4\nL5\n")
    assert changed_files(repo, "HEAD~1") == [ChangedFile("a.py", frozenset({1, 5}))]


def test_subdirectory_path_reports_paths_from_repository_root(repo: Path) -> None:
    (repo / "pkg").mkdir()
    write(repo, "pkg/a.py", FIVE)
    commit(repo)
    write(repo, "pkg/a.py", "L1\nl2\nl3\nl4\nl5\n")
    write(repo, "top.py", "x = 1\n")
    assert changed_files(repo / "pkg") == [
        ChangedFile("pkg/a.py", frozenset({1})),
        ChangedFile("top.py", frozenset({1})),
    ]


def test_user_diff_settings_do_not_change_the_result(repo: Path) -> None:
    git(repo, "config", "diff.noprefix", "true")
    git(repo, "config", "color.diff", "always")
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl4\nl5\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({1}))]


def test_diff_text_that_looks_like_a_header_is_not_a_file(repo: Path) -> None:
    write(repo, "a.py", "-- x\nkeep\n")
    commit(repo)
    # A removed line "-- x" prints as "--- x"; an added "++ b/z.py" prints as "+++ b/z.py".
    write(repo, "a.py", "++ b/z.py\nkeep\n")
    assert changed_files(repo) == [ChangedFile("a.py", frozenset({1}))]


def marker_script(folder: Path, name: str) -> tuple[Path, Path]:
    """A program that leaves a marker file behind if Git ever starts it."""
    marker = folder / f"{name}.ran"
    script = folder / f"{name}.sh"
    script.write_text(f'#!/bin/sh\necho ran > "{marker.as_posix()}"\ncat "$1"\n', newline="\n")
    script.chmod(0o755)
    return script, marker


def test_repository_settings_cannot_start_programs(repo: Path) -> None:
    fsmonitor, fsmonitor_ran = marker_script(repo.parent, "fsmonitor")
    textconv, textconv_ran = marker_script(repo.parent, "textconv")
    git(repo, "config", "core.fsmonitor", fsmonitor.as_posix())
    git(repo, "config", "diff.evil.textconv", textconv.as_posix())
    write(repo, ".gitattributes", "*.py diff=evil\n")
    write(repo, "a.py", FIVE)
    commit(repo)
    write(repo, "a.py", "L1\nl2\nl3\nl4\nl5\n")

    # Plain git does start both programs, so this test can tell the difference.
    git(repo, "diff", "HEAD")
    assert fsmonitor_ran.exists() and textconv_ran.exists()
    fsmonitor_ran.unlink()
    textconv_ran.unlink()

    assert changed_files(repo) == [ChangedFile("a.py", frozenset({1}))]
    assert not fsmonitor_ran.exists()
    assert not textconv_ran.exists()


def test_repository_filters_cannot_start_programs(repo: Path) -> None:
    clean, clean_ran = marker_script(repo.parent, "clean")
    process, process_ran = marker_script(repo.parent, "process")
    write(repo, ".gitattributes", "a.py filter=evil\nb.py filter=with.dot\n")
    write(repo, "a.py", FIVE)
    write(repo, "b.py", FIVE)
    commit(repo)  # before the filters exist, so committing does not start them
    git(repo, "config", "filter.evil.clean", f"{clean.as_posix()} %f")
    git(repo, "config", "filter.evil.required", "true")
    git(repo, "config", "filter.with.dot.process", process.as_posix())
    write(repo, "a.py", "L1\nl2\nl3\nl4\nl5\n")
    write(repo, "b.py", "l1\nL2\nl3\nl4\nl5\n")

    # Plain git does start both filters, so this test can tell the difference.
    subprocess.run(["git", "-C", str(repo), "diff", "HEAD"], capture_output=True, check=False)
    assert clean_ran.exists() and process_ran.exists()
    clean_ran.unlink()
    process_ran.unlink()

    assert changed_files(repo) == [
        ChangedFile("a.py", frozenset({1})),
        ChangedFile("b.py", frozenset({2})),
    ]
    assert not clean_ran.exists()
    assert not process_ran.exists()


def symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as error:  # Windows needs Developer Mode or admin rights for symlinks.
        pytest.skip(f"cannot create symbolic links here: {error}")


def test_untracked_symlink_outside_repository_is_not_followed(repo: Path) -> None:
    outside = repo.parent / "secret.py"
    outside.write_text("password = 'x'\n", encoding="utf-8")
    symlink(repo / "link.py", outside)
    assert changed_files(repo) == []


def test_tracked_symlink_moved_outside_repository_is_dropped(repo: Path) -> None:
    write(repo, "real.py", "x = 1\n")
    symlink(repo / "link.py", Path("real.py"))
    commit(repo)
    (repo / "link.py").unlink()
    outside = repo.parent / "secret.py"
    outside.write_text("password = 'x'\n", encoding="utf-8")
    symlink(repo / "link.py", outside)
    assert changed_files(repo) == []


def test_symlink_inside_repository_is_followed(repo: Path) -> None:
    write(repo, "a.py", "x = 1\n")
    commit(repo)
    (repo / "pkg").mkdir()
    write(repo, "pkg/real.py", "y = 2\nz = 3\n")
    symlink(repo / "link.py", Path("pkg/real.py"))
    assert changed_files(repo) == [
        ChangedFile("link.py", frozenset({1, 2})),
        ChangedFile("pkg/real.py", frozenset({1, 2})),
    ]


@pytest.mark.parametrize("base", ["-p", "--output=x", "--"])
def test_base_that_looks_like_an_option_is_rejected(repo: Path, base: str) -> None:
    with pytest.raises(ValueError, match="base"):
        changed_files(repo, base)


def test_unknown_base_raises_git_error(repo: Path) -> None:
    write(repo, "a.py", FIVE)
    commit(repo)
    with pytest.raises(GitError):
        changed_files(repo, "no-such-branch")


def test_folder_that_is_not_a_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(GitError):
        changed_files(tmp_path)


@pytest.mark.parametrize(
    ("quoted", "plain"),
    [
        ("a.py", "a.py"),
        ('"tab\\there.py"', "tab\there.py"),
        ('"say \\"hi\\".py"', 'say "hi".py'),
        ('"back\\\\slash.py"', "back\\slash.py"),
        ('"\\340\\252\\250.py"', "ન.py"),
    ],
)
def test_unquote_git_c_style_names(quoted: str, plain: str) -> None:
    assert _unquote(quoted) == plain
