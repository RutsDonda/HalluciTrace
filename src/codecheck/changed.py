"""Find the functions, imports and calls that a change touches, using tree-sitter."""

from collections.abc import Iterator
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

import tree_sitter_python
from tree_sitter import Language, Node, Parser

PARSER = Parser(Language(tree_sitter_python.language()))
SCOPES = ("function_definition", "class_definition")
IMPORTS = ("import_statement", "import_from_statement", "future_import_statement")


@dataclass(frozen=True)
class Function:
    """A function or method. Lines start at 1, and start_line includes its decorators."""

    name: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Import:
    module: str
    line: int
    relative: bool


@dataclass(frozen=True)
class Call:
    """`column` counts characters from 0, as Jedi does, and points at the called name."""

    line: int
    column: int
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class ChangedCode:
    functions: tuple[Function, ...]
    imports: tuple[Import, ...]
    calls: tuple[Call, ...]
    has_syntax_error: bool


def analyse(
    source: str, changed: AbstractSet[int], deleted_after: AbstractSet[int] = frozenset()
) -> ChangedCode:
    """Return what touches the changed lines. A node counts if any of its lines changed.

    `deleted_after` holds line numbers after which lines were only removed. They mark the
    function around them as changed, but add no imports or calls: there is no new code.
    """
    data = source.encode("utf-8")
    tree = PARSER.parse(data)
    nodes = list(_walk(tree.root_node))
    return ChangedCode(
        functions=_functions(nodes, changed, deleted_after),
        imports=_imports(nodes, changed),
        calls=_calls(nodes, changed, data.split(b"\n")),
        has_syntax_error=tree.root_node.has_error,
    )


def _walk(root: Node) -> Iterator[Node]:
    """Yield every node in source order, without recursion so deep code cannot overflow."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def _touches(node: Node, changed: AbstractSet[int]) -> bool:
    lines = range(node.start_point.row + 1, node.end_point.row + 2)
    return not changed.isdisjoint(lines)


def _text(node: Node | None) -> str:
    return (node.text or b"").decode("utf-8") if node is not None else ""


def _name(node: Node) -> str:
    return "".join(_text(node).split())


def _functions(
    nodes: list[Node], changed: AbstractSet[int], deleted_after: AbstractSet[int]
) -> tuple[Function, ...]:
    found = []
    for node in nodes:
        if node.type != "function_definition":
            continue
        parent = node.parent
        outer = parent if parent is not None and parent.type == "decorated_definition" else node
        start, end = outer.start_point.row + 1, outer.end_point.row + 1
        # A deletion after line d sits between d and d + 1. It belongs to the function when
        # start <= d <= end; d == end is where removing the function's last lines leaves it.
        if _touches(outer, changed) or any(start <= d <= end for d in deleted_after):
            found.append(Function(_qualified_name(node), start, end))
    return tuple(found)


def _qualified_name(node: Node) -> str:
    parts = []
    current: Node | None = node
    while current is not None:
        if current.type in SCOPES:
            parts.append(_text(current.child_by_field_name("name")))
        current = current.parent
    return ".".join(reversed(parts))


def _imports(nodes: list[Node], changed: AbstractSet[int]) -> tuple[Import, ...]:
    found: list[Import] = []
    for node in nodes:
        if node.type in IMPORTS and _touches(node, changed):
            found.extend(_modules(node))
    return tuple(found)


def _modules(node: Node) -> Iterator[Import]:
    line = node.start_point.row + 1
    if node.type == "future_import_statement":
        yield Import("__future__", line, False)
    elif node.type == "import_from_statement":
        module = node.child_by_field_name("module_name")
        if module is not None:
            yield Import(_name(module), line, module.type == "relative_import")
    else:
        for name in node.children_by_field_name("name"):
            dotted = name.child_by_field_name("name") if name.type == "aliased_import" else name
            if dotted is not None:
                yield Import(_name(dotted), line, False)


def _calls(nodes: list[Node], changed: AbstractSet[int], lines: list[bytes]) -> tuple[Call, ...]:
    found = []
    for node in nodes:
        if node.type == "call" and _touches(node, changed):
            name = _called_name(node.child_by_field_name("function"))
            if name is not None:
                row, byte_column = name.start_point
                column = _char_column(lines[row], byte_column)
                keywords = _keywords(node.child_by_field_name("arguments"))
                found.append(Call(row + 1, column, keywords))
    return tuple(found)


def _called_name(function: Node | None) -> Node | None:
    """The name being called: `f` in f(), `sort` in df.sort(). Others, like f()(), have none."""
    if function is not None and function.type == "identifier":
        return function
    if function is not None and function.type == "attribute":
        return function.child_by_field_name("attribute")
    return None


def _keywords(arguments: Node | None) -> tuple[str, ...]:
    if arguments is None or arguments.type != "argument_list":
        return ()
    found = []
    for child in arguments.children:
        name = child.child_by_field_name("name")
        if child.type == "keyword_argument" and name is not None:
            found.append(_text(name))
    return tuple(found)


def _char_column(line: bytes, byte_column: int) -> int:
    """Tree-sitter counts UTF-8 bytes; Jedi counts characters. 'ન' is 3 bytes but 1 character."""
    return len(line[:byte_column].decode("utf-8"))
