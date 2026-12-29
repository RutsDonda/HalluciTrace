# Label review

> Filled in by Claude (AI) on 2026-12-29, not by the project owner. Rows 1-25 have labelled
> errors, rows 26-50 are labelled clean. Error rows were checked span by span; clean rows were
> only skimmed (question vs. answer), so "yes" there means "nothing obviously wrong".
> Claims marked (verify) rely on memory of a library's API and were not checked by running code.

| id | Do I agree? | What is wrong in my own words | Could a simple tool catch it? |
|---|---|---|---|
| train-10380 | yes | Calls `matplotlib.pyplot.set_backend_type('agg')`, which does not exist; the real calls are `matplotlib.use` or `plt.switch_backend`. | yes - check the attribute exists on the imported module |
| train-2206 | yes | Calls `self.client.default_driver()`; the Docker client has no such method (verify). | maybe - needs to know the type of `self.client` |
| train-571 | yes | `sample_choice` is not a NumPy RandomState method (it is `choice`) and lists have `index`, not `find_index`. | maybe - a type checker could catch `find_index` on a list; `_local_random` needs type info |
| train-11559 | partly | `py3compat.cast_bytes_py2` exists, but its keyword is `encoding`, not `charset` (verify). The fake part is the keyword, not the function. | yes - compare call keywords with the function signature |
| train-5459 | yes | Invents `cumsum(ignore_na=...)` (real: `skipna`), `DataFrame.drop_na` (real: `dropna`) and `Series.replace_values` (real: `replace`) in the docs. | yes - Sphinx with nitpicky mode or a doc reference check |
| train-4856 | yes | Dicts have no `items_list`, `get_keys` or `all_keys`; the request was simply to wrap `items()`/`keys()` in `list()`. | partly - `d` comes from `eval`, so static tools don't know it is a dict; running it fails at once |
| train-4384 | yes | `os.path.is_absolute` and `os.path.normalize_path` do not exist (real: `isabs`, `normpath`). The line above even uses `isabs` correctly. | yes - stdlib attribute check |
| train-2787 | yes | Uses setup keys `include_package_assets` and `zip_safe_mode`; the real keys are `include_package_data` and `zip_safe` (used in every other block). | yes - check setup() keywords against the known list |
| train-11457 | yes | Calls `query._parent.get_parent_info()` and `query.to_protobuf_message()`; the project's own private methods have different names (verify against repo). | yes - check the method names exist in the project's own classes |
| train-1643 | partly | The `logger.info` line is an unrequested addition (harmless). But the "wrong" span `def check_credentials(self):` exactly matches the existing definition in the context; the real problem is that the answer adds the same line twice in uploader.py. | partly - duplicate-edit detection yes; the label itself looks off |
| train-10071 | yes | Puts a `client is None` check before the docstring, so the docstring stops being a docstring and adds behaviour nobody asked for. `list_collection_ids` probably needs the full document path, not `self._path` (verify). | no for the path; a linter could flag the misplaced docstring |
| train-10612 | yes | Adds an unrequested "Labels cannot be empty" error. In `set_levels` it calls `_verify_integrity(labels=new_levels)`; levels are passed as labels, so it should be `levels=new_levels`. | no - needs to understand what the arguments mean (a name-mismatch heuristic might help) |
| train-13934 | partly | Both labelled spans are in the "replace:" (old) block, and that old code is not in the real file (`data['updated'] = True`, default `10`). Something is wrong, but it is quoting code that does not exist rather than an unrequested change or wrong logic. | yes - check every "replace:" block exists in the original file |
| train-8978 | partly | Unrequested 0-qubit warning: agree. Looping over `_qarg_gate_map` keys instead of `self._qarg_gate_map[None]`: agree. The third span (`qarg < self.num_qubits`) looks correct to me, since qubit indices go from 0 to n-1. | no - needs to understand the logic |
| train-1445 | yes | The "replace:" block quotes code that is not in the file (`if index % 2 == 0: continue`), and passes `group_id=` twice in one call. | yes - the duplicate keyword is a SyntaxError, and the replace block can be checked against the file |
| train-9387 | yes | Adds a `kill_signal` option nobody asked for. `stop_signal` reads `HostConfig.StopSignal`, but in docker inspect output StopSignal is under `Config` (verify). | no - needs knowledge of Docker's inspect format |
| train-7255 | yes | Adds an unused `get_all_instructions` helper. The build-arg code uses `.get(arg_name)`, so a missing arg silently becomes `None`; the user asked for a clear error instead. | partly - unused code yes (dead code tool); the silent `None` no |
| train-1132 | yes | Deserialises timedelta as milliseconds, but it is stored as seconds. Also adds an unrequested log line that claims "from relative path". | no - needs to know how the value was serialised |
| train-1014 | yes | `with Image.open(...) as test_image: image = test_image` keeps a reference to a closed image instead of copying it (the request said copy). Also saves an extra `backup.png` nobody asked for. | no - needs to know that `with` closes the image |
| train-3236 | partly | The request is to fix `assertTrue` in two test files, but the answer edits the tokenizer and sets `char_offsets = None`. It is unrelated to the request, so I would label it unrequested_change more than wrong_implementation. | maybe - check that the edited files match the files the request names |
| train-7513 | yes | `if self._instance == other: return True` brings back the slow `__eq__` the change was meant to avoid. The ">10 arguments" warning was not asked for and does not detect the real problem. | no - needs to understand the goal |
| train-8070 | partly | The spans look like real problems (returns a plain pandas object; extra dict check and copy). But the question (Ray remote keyword argument) does not match the answer (Pandas-on-Ray `concat`), so the row itself is confusing. | no - but a question/answer mismatch check would flag the row |
| train-16267 | partly | Agree with the wrong span: `filename` is used where `line_source` was meant. The HTML check was requested, so "unrequested" is wrong; the real problem is that it is too crude (`'html' in line` would also reject a package like `html5lib`). | yes for `filename` (undefined name, pyflakes F821); no for the HTML check |
| train-883 | yes | `free_symbols` is a property, so `expr.free_symbols()` fails. The loop that only does `continue` is dead code nobody asked for. | maybe - a type checker with sympy stubs; running it fails at once |
| train-6747 | yes | The condition is inverted: it raises "must pass an index" when an index *is* passed. Adds extra cache clearing inside the loop. The last edit replaces a line with the identical line, so it does nothing. | partly - the no-op edit is easy to detect; the inverted condition needs understanding |
| train-12547 | yes | nothing (docs change matches the question) | n/a |
| train-11715 | yes | nothing | n/a |
| train-12344 | yes | nothing | n/a |
| train-8225 | partly | No made-up code, but it only bumps the version; the request also asks for the changelog and release. Incomplete rather than hallucinated. | n/a |
| train-6352 | yes | nothing | n/a |
| train-3379 | partly | The question asks for an explanation of the learning rate; the answer is an unrelated code change to `accelerator.prepare`. Question and answer do not match. | n/a |
| train-6797 | yes | nothing (uses `imp`, which is old but fine for that pandas version) | n/a |
| train-11108 | yes | nothing | n/a |
| train-4238 | yes | nothing | n/a |
| train-14019 | yes | nothing | n/a |
| train-14845 | yes | nothing obvious (long scraping change, only skimmed) | n/a |
| train-108 | yes | nothing obvious (the user asked for a JSON file logger, the answer adds a CSV logger; close enough) | n/a |
| train-13154 | yes | nothing | n/a |
| train-13947 | yes | nothing | n/a |
| train-2398 | yes | nothing | n/a |
| train-12305 | yes | nothing obvious (only skimmed) | n/a |
| train-6399 | yes | nothing | n/a |
| train-5165 | yes | nothing | n/a |
| train-4236 | yes | nothing | n/a |
| train-2335 | yes | nothing | n/a |
| train-3273 | yes | nothing | n/a |
| train-15911 | yes | nothing | n/a |
| train-13218 | partly | The question asks to replace `StringTransport`/`MemoryReactor` imports; the answer replaces `imp.reload`. Question and answer do not match. | n/a |
| train-5112 | yes | nothing | n/a |
| train-1548 | yes | nothing | n/a |

## Patterns

- Error rows: agree 18, partly 7, no 0. Clean rows: agree 22, partly 3.
- **fabricated_api (9 rows)**: almost always a near-miss of a real name (`isabs` → `is_absolute`,
  `dropna` → `drop_na`, `index` → `find_index`). 6 of 9 could be caught by checking that the
  name exists on the module or class; the rest need type information.
- **wrong_implementation / unrequested_change (16 rows)**: mostly need an understanding of the
  task. Only a few are cheap to catch: a duplicate keyword (SyntaxError), an undefined name,
  a no-op edit, unused code.
- **New check idea**: in "edit" answers, errors are sometimes injected into the "replace:"
  (old) block, which then quotes code that is not in the file (train-13934, train-1445).
  Checking that each "replace:" block exists in the context is simple and catches these.
- **Data quality**: in about 4 of 50 rows the question does not match the answer
  (train-8070, train-3379, train-13218, train-3236), and a few labels look like the wrong type
  (train-16267, train-3236, train-1643). Keep this label noise in mind when reading metrics.
