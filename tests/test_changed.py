import jedi
import pytest

from codecheck.changed import Call, Function, Import, analyse

ALL = frozenset(range(1, 100))

FUNCTIONS = """\
import functools


@functools.cache
def top():
    return 1


class A:
    def run(self):
        def inner():
            pass
        return inner

    @staticmethod
    async def fetch():
        pass


async def later():
    pass
"""


def test_functions_have_qualified_names_and_lines() -> None:
    assert analyse(FUNCTIONS, ALL).functions == (
        Function("top", 4, 6),
        Function("A.run", 10, 13),
        Function("A.run.inner", 11, 12),
        Function("A.fetch", 15, 17),
        Function("later", 20, 21),
    )


def test_only_functions_touching_changed_lines() -> None:
    names = [f.name for f in analyse(FUNCTIONS, frozenset({12})).functions]
    assert names == ["A.run", "A.run.inner"]


def test_changed_decorator_line_counts_for_its_function() -> None:
    names = [f.name for f in analyse(FUNCTIONS, frozenset({4})).functions]
    assert names == ["top"]


def test_function_nested_in_function() -> None:
    source = "def outer():\n    async def inner():\n        pass\n"
    assert analyse(source, ALL).functions == (
        Function("outer", 1, 3),
        Function("outer.inner", 2, 3),
    )


IMPORTS = """\
import os.path, sys as s
from collections import abc
from . import sibling
from ..pkg.mod import thing
from __future__ import annotations
from x import (
    a,
    b,
)
"""


def test_imports_on_changed_lines() -> None:
    assert analyse(IMPORTS, ALL).imports == (
        Import("os.path", 1, False),
        Import("sys", 1, False),
        Import("collections", 2, False),
        Import(".", 3, True),
        Import("..pkg.mod", 4, True),
        Import("__future__", 5, False),
        Import("x", 6, False),
    )


def test_unchanged_imports_are_left_out() -> None:
    assert analyse(IMPORTS, frozenset({2})).imports == (Import("collections", 2, False),)


def test_multi_line_import_counts_when_a_later_line_changed() -> None:
    assert analyse(IMPORTS, frozenset({8})).imports == (Import("x", 6, False),)


def test_import_inside_a_function() -> None:
    source = "def f():\n    import yaml\n"
    assert analyse(source, frozenset({2})).imports == (Import("yaml", 2, False),)


def test_call_with_keyword_arguments() -> None:
    source = 'df.sort(by="age", ascending=True, **extra)\n'
    assert analyse(source, ALL).calls == (Call(1, 3, ("by", "ascending")),)


def test_plain_and_nested_calls() -> None:
    source = "print(len(x), sep=',')\n"
    assert analyse(source, ALL).calls == (Call(1, 0, ("sep",)), Call(1, 6, ()))


def test_unchanged_calls_are_left_out() -> None:
    source = "a()\nb()\nc()\n"
    assert analyse(source, frozenset({2})).calls == (Call(2, 0, ()),)


def test_multi_line_call_counts_when_any_line_changed() -> None:
    source = "result = load(\n    path,\n    strict=True,\n)\nother()\n"
    assert analyse(source, frozenset({3})).calls == (Call(1, 9, ("strict",)),)


def test_chained_call_reports_the_line_of_the_method_name() -> None:
    source = "df = (\n    frame.groupby('a')\n    .agg(total='sum')\n)\n"
    calls = analyse(source, frozenset({3})).calls
    assert Call(3, 5, ("total",)) in calls


def test_call_without_a_name_is_skipped() -> None:
    source = "handlers[0]()\n(lambda: 1)()\nmake()()\n"
    assert analyse(source, ALL).calls == (Call(3, 0, ()),)


def test_call_inside_a_decorator() -> None:
    source = "@app.route('/x', methods=['GET'])\ndef view():\n    pass\n"
    assert analyse(source, frozenset({1})).calls == (Call(1, 5, ("methods",)),)


GUJARATI = 'greeting = "નમસ્તે"; df.sort(by="age")\n'


def test_columns_count_characters_not_bytes() -> None:
    (call,) = analyse(GUJARATI, ALL).calls
    assert call.column == GUJARATI.index("sort")
    assert call.column < GUJARATI.encode("utf-8").index(b"sort")


def test_column_points_jedi_at_the_called_name() -> None:
    source = 'def greet(name):\n    pass\n\nx = "નમસ્તે"; greet(name="a")\n'
    (call,) = analyse(source, frozenset({4})).calls
    (name,) = jedi.Script(source).goto(call.line, call.column)
    assert (name.name, name.line) == ("greet", 1)


def test_valid_code_has_no_syntax_error() -> None:
    assert analyse("x = 1\n", ALL).has_syntax_error is False


def test_syntax_error_is_flagged_and_other_calls_still_found() -> None:
    source = "def broken(:\n    pass\n\nprint(sep='')\n"
    result = analyse(source, ALL)
    assert result.has_syntax_error is True
    assert Call(4, 0, ("sep",)) in result.calls


AFTER_DELETION = """\
def outer():
    a = 1
    def inner():
        b = 2
        return b
    return inner


x = load()
"""


def test_deletion_inside_a_function_marks_it_changed() -> None:
    names = [f.name for f in analyse(AFTER_DELETION, frozenset(), {1}).functions]
    assert names == ["outer"]


def test_deletion_inside_a_nested_function_marks_both() -> None:
    names = [f.name for f in analyse(AFTER_DELETION, frozenset(), {4}).functions]
    assert names == ["outer", "outer.inner"]


def test_deletion_after_the_last_line_of_a_function_marks_it() -> None:
    # Removing a function's final lines leaves the gap right after its new last line.
    names = [f.name for f in analyse(AFTER_DELETION, frozenset(), {6}).functions]
    assert names == ["outer"]


@pytest.mark.parametrize("deleted_after", [0, 7, 9])
def test_deletion_outside_functions_marks_nothing(deleted_after: int) -> None:
    assert analyse(AFTER_DELETION, frozenset(), {deleted_after}).functions == ()


def test_deletion_reports_no_imports_or_calls() -> None:
    result = analyse(AFTER_DELETION, frozenset(), {8, 9})
    assert (result.imports, result.calls) == ((), ())


def test_nothing_changed_gives_empty_lists() -> None:
    result = analyse(FUNCTIONS, frozenset())
    assert (result.functions, result.imports, result.calls) == ((), (), ())
