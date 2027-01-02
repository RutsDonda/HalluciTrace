# codecheck

codecheck is a tool that checks AI-written Python code and proves each bug it reports. It is being
built in phases. Phase 1 built the evaluation tools (benchmark data, metrics, and one released
hallucination detector as a baseline). Phase 2, the current phase, builds the fast checks and the
`codecheck diff` command.

## Check a change

```bash
codecheck diff --python .venv/bin/python     # what changed in . since HEAD
codecheck diff --base main --repo path/to/project --python path/to/project/.venv/bin/python
codecheck diff --json               # the same report as JSON
codecheck diff --offline            # never ask PyPI
```

It looks only at lines the change adds or edits, including untracked files, and runs these
checks in parallel:

| Check | Finds | Proof it gives |
|---|---|---|
| packages | required packages (requirements files, `pyproject.toml`) that do not exist on PyPI, or have no files (error); imported modules that nothing installed or in the repository provides and whose name is no PyPI project, or one with no files (warning: a module can come from a package with another name, as `pywt` comes from PyWavelets, unless codecheck knows that name); very new, little-used packages (warning) | the PyPI address and its status |
| functions | called functions and keyword arguments that do not exist (Jedi) | library and version, the object's full name, the real signature |
| ruff | undefined names (error), unused names (warning) | Ruff's code and position |
| pyright | type errors, apart from missing imports | Pyright's version, rule and position |
| semgrep | SQL built from strings, `shell=True` with a built command, `eval`/`exec` on input, `yaml.load` without a safe loader (`src/codecheck/rules/python.yml`) | the rule and the matched line |

When two checks report the same problem (same file, line and name), they are shown once with
every proof. Example output, from a real run on a new ten-line file:

```text
app.py:8: error: unknown-function (functions)
    module json has no attribute 'parse'.
    proof: functions/unknown-function: Python 3.12.10 standard library; Jedi lists 22 members of module json, and 'parse' is not one of them
           pyright/reportAttributeAccessIssue: pyright 1.1.414 reported reportAttributeAccessIssue at app.py:8:10: "parse" is not a known attribute of module "json"

app.py:9: error: sql-built-from-strings (semgrep)
    The SQL passed to execute() is built from strings, so values can change the query (SQL injection). Pass the values as parameters instead.
    proof: semgrep 1.190.0 rule sql-built-from-strings (python.yml) matched app.py:9:5: conn.execute("SELECT * FROM users WHERE name = '" + name + "'")

app.py:4: warning: unknown-package (packages)
    Package 'fastjsonparse_codecheck_demo' (needed by module 'fastjsonparse_codecheck_demo', which is not installed or in the repository) does not exist on PyPI. This is a warning, not proof: the module may come from a package with a different name that codecheck does not know, as pywt comes from PyWavelets.
    proof: GET https://pypi.org/pypi/fastjsonparse-codecheck-demo/json returned 404

Findings: 3 (2 errors, 1 warning). Could not be checked: 1. Checks failed: 0. Time: 5.2 s.
```

"Could not be checked" counts calls and names a check could not decide. They are never reported
as bugs. When nothing is found, codecheck prints "No problems found by these checks": that does
not mean the code is correct.

Exit codes: `0` no errors, `1` at least one error, `2` a check failed or the input was bad (an
error finding still gives `1`).

Name the project's Python with `--python`, for example `--python .venv/bin/python`
(`.venv\Scripts\python.exe` on Windows). codecheck never looks for one by itself: a repository
could ship a fake `.venv` that runs anything, and codecheck never runs the code it checks.
Without `--python`, function checks are limited to the standard library and the packages
installed with codecheck, and the report says so. Jedi and Pyright start only the Python you
name, to learn which packages the project has installed.

## Install

codecheck needs Python 3.12 or newer; it is developed and tested on 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # add ,data or ,eval for those extras
```

## Test

```bash
ruff check .
ruff format --check .
pytest
```

Or in Docker:

```bash
docker build -t codecheck .
docker run --rm codecheck
```

## Data and credit

The evaluation uses the `lettucedetect-code-agent` subset of
[KRLabsOrg/lettucedetect-code-hallucination](https://huggingface.co/datasets/KRLabsOrg/lettucedetect-code-hallucination)
(commit `7918f36fee755a8e15647a35e71653e6b321dda9`) by Ádám Kovács, Bowei He, Xue Liu,
István Boros, Szilveszter Tóth and Gabor Recski, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Paper: Kovács et al., "Beyond Document Grounding: Span-Level Hallucination Detection over Code,
Tool Output, and Documents", GroundLM 2026 workshop.
[ACL Anthology](https://aclanthology.org/2026.groundlm-1.44/) ·
[arXiv:2607.00895](https://arxiv.org/abs/2607.00895)

Changes: `eval/prepare_data.py` keeps only the code-agent rows, adds an `id` field
(`test-0`, `test-1`, ...) and parses the `metadata` JSON string. The dataset itself is not
included in this repository; the examples quoted in `notes/baseline.md` are taken from it.

The baseline model is
[KRLabsOrg/lettucedect-v2-mmbert-base](https://huggingface.co/KRLabsOrg/lettucedect-v2-mmbert-base),
run with [LettuceDetect](https://github.com/KRLabsOrg/LettuceDetect) 0.2.3.
