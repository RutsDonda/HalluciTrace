"""Confirm each planted case without codecheck, and save the evidence with the date.

- Packages: ask PyPI directly (an invented one must answer 404, a real one 200), or check
  that a module is in the standard library or in the case's own repository files.
- Functions: look the name up on the real object (hasattr, dir) and read the source file that
  defines it, in the installed versions of the libraries.
- Arguments: read the parameters of the real callable with inspect.signature, and of the class
  that receives **kwargs when there is one.

The `setup`, `object` and `callable` strings come from this benchmark's own files, which we
wrote; they are evaluated to reach installed libraries, never code from a checked repository.

Usage: python benchmarks/confirm.py benchmarks/planted.jsonl benchmarks/practice.jsonl
"""

import inspect
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import ModuleType
from typing import Any

KEYWORD_KINDS = (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
LIBRARY_DISTRIBUTIONS = {
    "PyYAML": "PyYAML",
    "pandas": "pandas",
    "numpy": "numpy",
    "requests": "requests",
    "click": "click",
    "jedi": "jedi",
    "pydantic": "pydantic",
    "rich": "rich",
}


def pypi_status(package: str) -> int | str:
    name = re.sub(r"[-_.]+", "-", package).lower()
    url = f"https://pypi.org/pypi/{name}/json"
    request = urllib.request.Request(url, headers={"User-Agent": "codecheck-planted-confirm"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        return error.code
    except OSError as error:
        return f"no answer: {error}"


def confirm_package(case: dict[str, Any]) -> tuple[bool, str]:
    package = case["package"]
    if package == "stdlib":
        top = case["code"].split()[1].split(".")[0]
        return top in sys.stdlib_module_names, f"{top!r} in sys.stdlib_module_names"
    if package == "repository":
        return bool(case.get("files")), f"defined in the case's files: {sorted(case['files'])}"
    status = pypi_status(package)
    wanted = 404 if case["expected"] else 200
    url = f"https://pypi.org/pypi/{re.sub(r'[-_.]+', '-', package).lower()}/json"
    return status == wanted, f"GET {url} returned {status}"


def resolve(setup: str, expression: str) -> Any:
    # Our own benchmark text, used to reach installed libraries; never a checked repository's.
    namespace: dict[str, Any] = {}
    exec(setup, namespace)  # noqa: S102 - see the comment above
    return eval(expression, namespace)


def confirm_function(case: dict[str, Any]) -> tuple[bool, str]:
    target = case["target"]
    if target is None:
        return True, "no object to look up; see why"
    obj = resolve(target["setup"], target["object"])
    name = target["name"]
    present = hasattr(obj, name)
    evidence = [f"hasattr({target['object']}, {name!r}) is {present}"]
    evidence.append(_source_evidence(obj, name))
    if (
        hasattr(type(obj), "__getattr__")
        or isinstance(obj, ModuleType)
        and hasattr(obj, "__getattr__")
    ):
        evidence.append("the object defines __getattr__")
    return present != bool(case["expected"]), "; ".join(evidence)


def _source_evidence(obj: Any, name: str) -> str:
    """Where the name is defined: the module's own names, or the classes the object inherits."""
    if inspect.ismodule(obj):
        defined = name in vars(obj)
        return f"module {obj.__name__} {'defines' if defined else 'does not define'} {name!r}"
    classes = obj.__mro__ if inspect.isclass(obj) else type(obj).__mro__
    owner = next((cls for cls in classes if name in vars(cls)), None)
    if owner is not None:
        return f"defined by class {owner.__module__}.{owner.__qualname__}"
    shown = ", ".join(f"{cls.__module__}.{cls.__qualname__}" for cls in classes)
    return f"none of its classes defines {name!r} ({shown})"


def confirm_argument(case: dict[str, Any]) -> tuple[bool, str]:
    target = case["target"]
    func = resolve(target["setup"], target["callable"])
    keyword = target["keyword"]
    try:
        params = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return _doc_evidence(case, func, keyword)
    accepted = {p.name for p in params if p.kind in KEYWORD_KINDS}
    spread = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    evidence = f"inspect.signature({target['callable']}) {'has' if keyword in accepted else 'has no'} {keyword!r}"
    if keyword in accepted:
        return not case["expected"], evidence
    if not spread:
        return bool(case["expected"]), evidence + " and no **kwargs"
    receiver = target.get("forwards_to")
    if receiver is None:
        documented = re.search(rf"\b{re.escape(keyword)}\b", inspect.getdoc(func) or "")
        evidence += f"; it takes **kwargs and its documentation {'names' if documented else 'does not name'} {keyword!r}"
        return not case["expected"], evidence
    received = resolve(target["setup"] + f"\nimport {receiver.split('.')[0]}", receiver)
    names = set(inspect.signature(received).parameters)
    takes = keyword in names
    evidence += f"; it passes **kwargs to {receiver}, whose signature {'has' if takes else 'has no'} {keyword!r}"
    return takes != bool(case["expected"]), evidence


def _doc_evidence(case: dict[str, Any], func: Any, keyword: str) -> tuple[bool, str]:
    doc = inspect.getdoc(func) or ""
    documented = re.search(rf"\b{re.escape(keyword)}\b", doc) is not None
    names = "names" if documented else "does not name"
    # Python 3.12 has no signature for some built-ins (str.format, functools.partial) and
    # writes it as the documentation's first line instead, such as "S.format(*args, **kwargs)".
    if re.match(r"[\w.]+\(.*\*\*\w+", doc):
        evidence = f"no signature; its documentation shows **kwargs and {names} {keyword!r}"
        return not case["expected"], evidence
    evidence = f"no signature; the documentation {names} {keyword!r}"
    return documented != bool(case["expected"]), evidence


def confirm(case: dict[str, Any]) -> dict[str, Any]:
    compile(case["code"], case["id"], "exec")  # syntax only; nothing is run
    check = {"package": confirm_package, "function": confirm_function, "argument": confirm_argument}
    try:
        ok, evidence = check[case["kind"]](case)
    except Exception as error:  # noqa: BLE001 - a case that cannot be confirmed is reported
        ok, evidence = False, f"could not confirm: {error!r}"
    return {"id": case["id"], "confirmed": ok, "evidence": evidence}


def versions() -> dict[str, str]:
    found = {"python": sys.version.split()[0]}
    for name in sorted(set(LIBRARY_DISTRIBUTIONS.values())):
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = "not installed"
    return found


def main() -> None:
    date = datetime.now(UTC).isoformat(timespec="seconds")
    for source in map(Path, sys.argv[1:]):
        cases = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
        results = [confirm(case) for case in cases]
        out = source.with_name(source.stem + ".confirmed.json")
        report = {"date": date, "versions": versions(), "cases": results}
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        failed = [r for r in results if not r["confirmed"]]
        print(f"{source}: {len(results) - len(failed)} of {len(results)} confirmed -> {out}")
        for result in failed:
            print(f"  NOT CONFIRMED {result['id']}: {result['evidence']}")


if __name__ == "__main__":
    main()
