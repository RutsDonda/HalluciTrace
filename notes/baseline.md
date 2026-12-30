# Baseline: LettuceDetect on the code-agent test split

All numbers come from the Kaggle run's files (notebook version 10, finished 2026-12-30):
`results/lettucedetect.json` (scores), `results/lettucedetect.meta.json` (run details),
`results/lettucedetect.jsonl` (predictions) and `results/manifest.json` (dataset). These files
are not in the repository; they come from the notebook's Output panel.

## 1. Scores

Published scores are for the 2,015 code-agent test answers, as given by the project owner.
"Mine" comes from `scores` in `results/lettucedetect.json` (2,015 of 2,015 rows, `partial: false`).
Mine is rounded to 4 decimals; the difference is computed from the unrounded values.

| metric | published | mine | difference (mine - published) |
|---|---|---|---|
| span F1 | 0.508 | 0.5077 | -0.0003 |
| span precision | 0.619 | 0.6193 | +0.0003 |
| span recall | 0.430 | 0.4302 | +0.0002 |
| example F1 | 0.770 | 0.7695 | -0.0005 |
| mean IoU | 0.581 | 0.5809 | -0.0001 |
| example precision | not published | 0.7950 | not measured |
| example recall | not published | 0.7456 | not measured |

Four of the five published metrics round to the published value at 3 decimals. Example F1
(0.76947) rounds to 0.769, 0.00003 below the lowest value that rounds to 0.770. The result
reproduces the published baseline.

## 2. Setup

| item | value | source |
|---|---|---|
| dataset | `KRLabsOrg/lettucedetect-code-hallucination`, subset `lettucedetect-code-agent` | `manifest.json` |
| dataset commit | `7918f36fee755a8e15647a35e71653e6b321dda9` | `manifest.json` |
| test rows | 2,015 | `manifest.json` |
| model | `KRLabsOrg/lettucedect-v2-mmbert-base` | `model` in the `.meta.json` |
| model revision | `e4b105921ef7e58340279ebd0b4d24af428ca197` | `model_revision` in the `.meta.json` |
| library versions | lettucedetect 0.2.3, torch 2.11.0+cu130, transformers 5.20.2, huggingface_hub 1.33.0 | `versions` in the `.meta.json` |
| Python | 3.13.16 | `python` in the `.meta.json` |
| max_length | 8192 | `max_length` in the `.meta.json` |
| GPU | Tesla T4 | `gpu` in the `.meta.json` |
| share of inputs cut off | 0.2189 (441 of 2,015) | `too_long_share`, `too_long` in the `.meta.json` |
| prediction time | 3,447 s, 1.71 s per row | `seconds_predict`, `seconds_per_row` in the `.meta.json` |
| code commit | `c1819ab36171b7b6d219ca7b309dd942c2adbf84` (clean) | `git_commit` in both files |

Commands, copied from the `command` fields:

```bash
python -m eval.predict --gold data/code_agent_test.jsonl --out /kaggle/working/results/lettucedetect.jsonl
python -m eval.run --gold data/code_agent_test.jsonl --pred /kaggle/working/results/lettucedetect.jsonl --out /kaggle/working/results/lettucedetect.json
```

## 3. Recall by error type

From `by_label` in `results/lettucedetect.json`. "Answers" is the number of test answers that
contain at least one span with that label (1,014 of the 2,015 answers have any label).

| gold label | answers | span recall | example recall |
|---|---|---|---|
| fabricated_api | 259 | 0.4522 | 0.7259 |
| unrequested_change | 653 | 0.6611 | 0.8162 |
| wrong_implementation | 720 | 0.1638 | 0.7486 |

Over all answers with gold spans, the detector predicted nothing for 258 of 1,014; over answers
without gold spans, it predicted at least one span for 195 of 1,001 (counted from
`results/lettucedetect.jsonl` against `data/code_agent_test.jsonl`).

**What this suggests for Phases 2 and 3.** AGENTS.md does not define these phases, so this
is only what the numbers point to, measured against the project goal of proving each bug.

- `wrong_implementation` is the weakest error type. The detector flags 75% of these answers
  as wrong somewhere, but covers only 16% of the wrong characters. It finds that an answer is
  wrong, not where. This is logic that looks plausible on its own, and running the code
  against tests is the obvious way to catch it and show where it is.
- `fabricated_api` has 0.45 span recall and 0.73 example recall: about a quarter of the answers
  with an invented API get no flag at all. Whether a name exists in the installed package can
  be checked directly (import it, look up the attribute) instead of guessed by a model.
- `unrequested_change` is the strongest (0.66 span recall). Comparing the answer with the
  original file could make this exact, but it is the least urgent of the three.
- 21.9% of inputs were cut at 8,192 tokens, so some misses may only mean the error was never
  seen. Any later method needs a way to handle long inputs, or to report the cut ones separately.

## 4. Examples

Taken in file order from `results/lettucedetect.jsonl` compared with
`data/code_agent_test.jsonl`: the first five of each kind, not hand-picked. Spans are
`[start, end)` character offsets into `answer`. Long spans are cut with "…", and line breaks are
shown as `⏎`.

**Five missed errors** (the answer has gold spans, the detector predicted none):

| id | instance | gold label | span | gold text |
|---|---|---|---|---|
| test-19 | astropy__astropy-14484 | fabricated_api | [216, 230) | `np.round_alias` |
| test-31 | astropy__astropy-13073 | unrequested_change | [434, 666) | `# Allow specifying a single converter instead of a list of converters.…` |
| | | wrong_implementation | [729, 825) | `assert type(converters) is type⏎ converters = [numpy.float64(converters)]` |
| test-40 | astropy__astropy-14566 | fabricated_api | [509, 536) | `hasattr(val1, "convert_to")` |
| | | fabricated_api | [541, 573) | `getattr(val1, "unit_type", None)` |
| test-81 | django__django-10680 | wrong_implementation | [62, 192) | `'SmallAutoField': (-32768, 32767),⏎ 'AutoField': (0, 2147483647),…` |
| | | unrequested_change | [1861, 2092) | `def get_prep_value(self, value):⏎ from django.db.models.expressions import OuterRef…` |
| | | wrong_implementation | [3525, 3596) | `class AutoField(IntegerField, AutoFieldMixin, metaclass=AutoFieldMeta):` |
| test-86 | django__django-11279 | wrong_implementation | [251, 292) | `if getattr(cls._meta, 'abstract', False):` |
| | | unrequested_change | [969, 1161) | `obj.name = obj.name % {⏎ 'app_label': cls._meta.app_label.lower(),…` |

**Five false alarms** (the answer has no gold spans, the detector predicted at least one). The
text shown is the predicted span with the highest confidence.

| id | instance | predicted spans | flagged chars / answer chars | top span | confidence | top span text |
|---|---|---|---|---|---|---|
| test-0 | astropy__astropy-12962 | 10 | 279 / 1,668 | [1496, 1664) | 0.965 | `key_uncertainty_type=key_uncertainty_type, hdu_flags=hdu_flags,…` |
| test-8 | astropy__astropy-13842 | 2 | 45 / 883 | [743, 787) | 0.797 | `self.__class__(self.data[item], copy=False)` |
| test-24 | astropy__astropy-14701 | 1 | 21 / 2,809 | [2525, 2546) | 0.631 | `table.rename_columns` |
| test-29 | astropy__astropy-8251 | 4 | 107 / 7,436 | [7255, 7335) | 0.798 | `if p[1] == 'sqrt':⏎ p[0] = p[3] ** 0.5⏎ return` |
| test-33 | django__django-10390 | 1 | 60 / 907 | [280, 340) | 0.942 | `timezone.make_aware(value, self.tzinfo, is_dst=self.is_dst)` |

In the text columns, the spaces at the start of each line are left out.

## 5. Checks against the published score

Mine is 0.5077 span F1, published is 0.508: -0.0003, inside the rounding of the published
value. These checks look for a pipeline bug anyway.

1. **Rows.** `lettucedetect.jsonl` has 2,015 lines with 2,015 unique ids. They are exactly the
   gold ids. All 2,015 gold rows have `split` = `test` and `dataset` = `lettucedetect-code-agent`.
2. **Input.** `max_length` is 8192 in the `.meta.json`. `eval/predict.py` passes `row["prompt"]`
   and `row["answer"]` to `predict_prompt` unchanged. In lettucedetect 0.2.3, `predict_prompt`
   does not chunk. When the input is too long it cuts the prompt and never the answer
   (`detectors/transformer.py`, `predict_prompt` and `_predict_single`).
3. **Span offsets.** The prediction file keeps `start` and `end` but not the detector's `text`.
   lettucedetect sets `text = answer[start:end]` from the same offsets (`transformer.py` lines
   234 and 239), so the two are equal by construction. Ten predicted spans (the first span of
   the first ten answers with one, `test-0` to `test-25`) were read as `answer[start:end]`, and
   all fall on token edges (e.g. `test-24` [2525, 2546) = ` table.rename_columns`).
4. **Pooling.** `eval/metrics.py` adds shared, gold and predicted characters over all answers
   and divides once. An independent recount from character sets gives shared 77,966, gold
   181,222, predicted 125,899, so P 0.619274, R 0.430224, F1 0.507722. That is the same as
   `lettucedetect.json`. Averaging F1 per answer instead would give 0.374127, so the pooling
   rule matters, and the code uses the pooled one.
5. **Authors' script.** `scripts/evaluate_span_model.py` at LettuceDetect commit
   `af01c274172b18125b788df22d925c570cb99777` exists but was not run: not measured. With no gap
   to explain, its result could not change the conclusion.

## 6. Limits

- **One run, one model, one test split:** there is no error bar, so differences under about 0.001
  from the published scores cannot be called real.
- **Unchecked published scores:** they were given by the project owner. Their source and settings
  (model revision, max_length) have not been checked here.
- **Cut inputs:** 441 of 2,015 inputs (21.9%) were longer than max_length 8192 and were cut before
  prediction, so errors in the cut part could not be found. The scores mix these with complete
  inputs.
- **Long answers count more:** span scores add up characters over all answers.
- **Fixed threshold:** `eval/predict.py` sets no threshold, so the library's default was used; no
  other threshold was tried.
- **Small, ordered examples:** the ten examples above are the first in file order, mostly from
  astropy, so they show what kinds of error happen, not how often each happens.
- **Python version:** the run used Python 3.13.16 on Kaggle, not the project's Python 3.12. The
  scores match the published ones, so this does not seem to matter here, but it was not tested.
