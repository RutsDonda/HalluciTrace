# Phase 2 benchmark: planted hallucinations

`benchmarks/planted.jsonl` holds 200 cases: 100 with an invented package, function or keyword
argument, and 100 real ones with the same mix. `eval/planted.py` writes them into temporary Git
repositories and runs the same code as `codecheck diff --json` on them.

## Results

One run of the 200 cases, saved in `results/planted.json`.

| | Result |
|---|---|
| Invented cases caught | **96 of 100** |
| packages | 50 of 50 |
| functions | 30 of 30 |
| keyword arguments | 16 of 20 |
| False alarms on real cases | **2 of 100** (2 of 50 packages, 0 of 30 functions, 0 of 20 arguments) |
| Cases marked unknown | 8 (`fake-arg-19`, `real-fn-16`, `real-fn-17`, `real-fn-18`, `real-fn-24`, `real-fn-26`, `real-fn-29`, `real-arg-20`) |
| Checks that failed | 0 |

Run on 2027-01-01T11:09:21Z from a clean checkout at commit `dc95a23` (after the fix for the
bug found in review, below), with `codecheck` imported from that checkout's `src/` (both
recorded in the results). Python 3.12.10 (as AGENTS.md asks), codecheck 0.1.0, jedi 0.20.2,
ruff 0.17.8, pyright 1.1.414, semgrep 1.190.0, pandas 3.1.2, numpy 2.6.0, requests 2.34.2,
PyYAML 6.0.5. PyPI was asked live. The run before the fix (commit `49d8c74`, 2026-12-31, numpy
2.5.5) gave the same result for every case.

Earlier runs used Python 3.13.5 with the same 96 package versions (commits `5c10129` and
`f06a79f`). Every case got the same result on both. The only change in any message is that 3.13
names the class `pathlib._local.Path` and 3.12 names it `pathlib.Path` (`fake-fn-20`).

These numbers come from cases we wrote ourselves, so they show which mistakes codecheck can and
cannot catch. They are not a measure of how often it catches mistakes in real AI-written code.

## How the benchmark was built

- **Each case** has `id`, `kind` (package, function or argument), `code`, `line`, `expected`
  (the rule that must be reported, or null for a real case) and `why`. Package cases also name
  the PyPI project (`package`). Function and argument cases name the `library` and a `target`,
  which `benchmarks/confirm.py` uses. A few real cases have `files` (modules in the same
  repository) and one has a `path` inside a package, for a relative import.
- **Written first.** All 200 cases, and 20 separate practice cases (`benchmarks/practice.jsonl`),
  were written before codecheck ran on any of them.
- **Confirmed without codecheck** by `benchmarks/confirm.py`, saved with the date and library
  versions in `benchmarks/*.confirmed.json` (2026-12-31T15:26:08Z, Python 3.12.10; first done
  on 3.13.5 at 13:38:28Z with the same outcome for every case). On 3.12, `inspect.signature`
  cannot read `str.format` or `functools.partial`, so for those the signature is read from the
  first line of the documentation, where 3.12 writes it (`real-arg-18`, `real-arg-19`):
  - Every invented package: `GET https://pypi.org/pypi/NAME/json` returned 404. None was installed.
  - Every real package: its PyPI project returned 200, or the module is in the standard library or
    in the case's own files. For renamed imports (cv2 → opencv-python and others), the link
    between import name and project is from the projects' documentation.
  - Every invented function: `hasattr` is False on the real object, and none of the classes it
    inherits from defines the name (or the module does not), in the installed version.
  - Every invented argument: `inspect.signature` of the real callable has no such parameter. When
    it takes `**kwargs`, the signature of the class that finally receives them was checked too
    (for example `requests.get` → `requests.Session.request`, `json.dumps` → `json.JSONEncoder`).
  - Real functions and arguments were confirmed the same way, the other way round.
- **Scoring.** An invented case is caught only when its expected rule is reported on its line,
  as the finding's own rule or in a proof joined into it. A real case is a false alarm when any
  finding at all is reported in its files.
- **Invented on purpose.** AGENTS.md says never to invent a package or function. These are
  invented as test inputs only, each confirmed not to exist; they are never claimed to be real.

## The bug fixed with the practice cases

Before the benchmark ran, codecheck reported real code such as `(root / "a.txt").write_text(...)`
as an error. That was found when codecheck was run on this repository. The first practice run
showed the same 3 false alarms (practice-01 to 03).

- **Cause:** typeshed types `Path / str`, `Path.parent` and `with_suffix()` as returning `Self`.
  Jedi 0.20.2 reads `Self` as the class that defines the method, so it sees a `PurePath`, which
  has no `write_text`, `mkdir` or `exists`.
- **Fix:** an error from the functions check is now reported only when Pyright, which reads
  `Self` correctly, reports the same name on the same line. For a wrong keyword argument, a
  Pyright call error that names the called function also counts, because with overloads Pyright
  names the function, not the argument (found with practice-20, `open(newline_mode=...)`).
  Without that agreement, or when Pyright did not run, the call becomes unknown.
- **Practice results:** 9 of 9 caught and 3 of 11 false alarms before the fix; 9 of 9 and 0 of
  11 after it (`results/planted-practice.json`). No case was changed.

## The bug found in review: real imports reported as invented

A review on 2027-01-01 (at commit `fbdb382`, with a bare Python 3.12 virtual environment as
`--python`) found that codecheck reported real modules as invented packages, as errors:

| Import | Comes from | codecheck said |
|---|---|---|
| `mpl_toolkits` | matplotlib | unknown-package: `pypi.org/pypi/mpl-toolkits/json` returned 404 |
| `pywt` | PyWavelets | unknown-package: 404 |
| `_cffi_backend` | cffi | unknown-package: 404 |
| `pyximport` | Cython | unknown-package: 404 |
| `absl` | absl-py | empty-package: PyPI's `absl` exists but has no files |

- **Cause:** when a module is not installed and its name is not in
  `resources/import_names.json` (82 names), codecheck asks PyPI about the import name itself.
  A 404 proves that no PyPI project has that name. It does not prove the import is invented,
  because a module can come from a project with another name. The benchmark did not show this:
  its real package cases are all installed or in the list.
- **Fix:** for such an import name, a 404 or a project without files is now a **warning**,
  with a message that says it is not proof. Exit code 0. It stays an **error** when the name
  really is a PyPI name: a requirement in `requirements*.txt` or `pyproject.toml`, or an import
  whose project codecheck knows (cv2 → opencv-python).
- **Effect on the benchmark:** none on the numbers, since a case counts as caught by rule and
  line. But the 50 invented packages are now caught as warnings, not errors. All 50 are
  imports with unknown names, so on its own codecheck can no longer prove an invented import.
  A larger list of import names would turn more of them back into errors.

## Every miss

| Case | Code | Why it was missed |
|---|---|---|
| `fake-arg-07` | `json.dumps({"a": 1}, pretty=True)` | `json.dumps` takes `**kw` and passes it to `JSONEncoder`. The functions check never reports a keyword that `**kwargs` may accept, and the typeshed stub declares `**kwds: Any`, so Pyright accepts it too. It fails only at run time (TypeError). |
| `fake-arg-08` | `json.loads(text, strict_mode=True)` | The same: `**kw` goes to `JSONDecoder`, and both tools accept it. |
| `fake-arg-09` | `pd.read_csv("people.csv", seperator=",")` | pandas 3.1.2 types its `**kwds` as `Unpack[_read_shared[...]]` (a list of allowed keywords, PEP 692). Jedi reads that as plain `**kwargs` and accepts any keyword. Pyright understood it and reported `reportCallIssue` on the right line, but with its own rule, so it does not count as caught. |
| `fake-arg-19` | `np.zeros(3, fill_value=0.0)` | numpy 2.5.5's stubs define `zeros` with Python 3.12 generic syntax (`def zeros[DTypeT: np.dtype](...)`, 78 functions in `multiarray.pyi` alone). Jedi cannot find that definition, so the call is unknown. Pyright again reported `reportCallIssue` with its own rule. |

So 2 of the 4 misses (`fake-arg-09`, `fake-arg-19`) were still shown to the user as Pyright
errors on the right line; the other 2 pass through `**kwargs` and no checker caught them.

## Every false alarm

| Case | Code | What was reported | Why |
|---|---|---|---|
| `real-pkg-11` | `requests.utils.quote("a b")` | pyright `reportPrivateImportUsage`: "quote" is not exported from `requests.utils` | It works: `requests.utils` imports `quote` from `requests.compat`, which takes it from `urllib.parse`. Pyright reports a name that a module uses but does not re-export. This is a style rule, not a bug. |
| `real-pkg-17` | `@attr.s` class with `x = attr.ib()`, then `Point(1)` | pyright `reportGeneralTypeIssues` (field without a type annotation) and `reportCallIssue` (expected 0 positional arguments) | It works: attrs' classic API does not need annotations. Pyright treats `attr.s` as a dataclass transform, which does. Both errors are Pyright's mistake. |

Neither came from the hallucination checks (packages, functions, Semgrep). Both are Pyright
type errors on correct code.

## Every unknown

| Case | Why it is unknown |
|---|---|
| `real-fn-16`, `real-fn-17`, `real-fn-18` | The `Path` / `Self` problem above. The functions check said "no such method"; Pyright did not agree, so nothing was reported. Without the fix these 3 would have been false alarms. |
| `real-arg-20` | `yaml.dump(data, sort_keys=False)` is correct. The functions check said `yaml.dump` has no `sort_keys`; Pyright did not agree. Without the fix this would have been a false alarm too. |
| `real-fn-24` | `frame.age.mean()`: `frame.age` is a column reached as an attribute, which Jedi cannot know. |
| `real-fn-29` | `rows.sort_by(...)` on an untyped argument: nothing can say what `rows` is. |
| `real-fn-26`, `fake-arg-19` | numpy's new generic stub syntax (see the misses): Jedi cannot find `arange` or `zeros`. |

## What this shows

- **Invented packages and functions were all caught** (80 of 80), each with proof: the PyPI
  address and status, or the library, version and member list.
- **Keyword arguments are the weak spot** (16 of 20). Anything passed through `**kwargs` is
  invisible to the functions check, and new typing features (PEP 692 `Unpack`, PEP 695 generics)
  are not understood by Jedi 0.20.2.
- **Jedi alone gave wrong errors** (the `Self` problem, `yaml.dump`). Requiring Pyright's
  agreement removed them; the cost is that a mistake only Jedi sees is now unknown.
- **The 2 false alarms are Pyright's**, on correct code. If Pyright is kept for general type
  errors, some of those will reach users. Limiting it to a list of rules would be a decision for
  a later task.

## Rerun

```bash
pip install -e ".[dev]"          # so eval/planted.py uses this checkout's codecheck
python -m eval.planted           # writes results/planted.json
python -m eval.planted --cases benchmarks/practice.jsonl --out results/planted-practice.json
python benchmarks/confirm.py benchmarks/planted.jsonl benchmarks/practice.jsonl
```

Run these from the checkout's root folder. `eval/planted.py` records the git commit of the current
folder, so it stops unless `codecheck` was imported from that folder's `src/codecheck`. Without
this check, an editable install made from another checkout (for example `main`, when running in a
worktree) ran that checkout's code: a rerun in this worktree gave 6 false alarms instead of 2,
while recording this branch's commit. If it stops, run with `PYTHONPATH=src`. The folder that was
used is saved as `codecheck_source` in the results.
