# Baseline: LettuceDetect on the code-agent test split

> **Status: incomplete.** The full run's output files (`results/lettucedetect.json`,
> `results/lettucedetect.jsonl`, `results/lettucedetect.meta.json`) are not in this repository
> and the `eval.run` output was not provided. Every value that would come from them says
> "not measured". Fill them in from those files; do not estimate them.

## 1. Scores

Published scores are for the 2,015 code-agent test answers, as given by the project owner.
"Mine" comes from `scores` in `results/lettucedetect.json`.

| metric | published | mine | difference (mine - published) |
|---|---|---|---|
| span F1 | 0.508 | not measured | not measured |
| span precision | 0.619 | not measured | not measured |
| span recall | 0.430 | not measured | not measured |
| example F1 | 0.770 | not measured | not measured |
| mean IoU | 0.581 | not measured | not measured |

## 2. Setup

| item | value | source |
|---|---|---|
| dataset | `KRLabsOrg/lettucedetect-code-hallucination`, subset `lettucedetect-code-agent` | `data/manifest.json` |
| dataset commit | `7918f36fee755a8e15647a35e71653e6b321dda9` | `data/manifest.json` |
| test rows | 2,015 | `data/manifest.json` |
| model | not measured (the script default is `KRLabsOrg/lettucedect-v2-mmbert-base`) | `model` in the `.meta.json` |
| model revision | not measured | `model_revision` in the `.meta.json` |
| library versions | not measured | `versions` in the `.meta.json` |
| max_length | not measured (the script default is 8192) | `max_length` in the `.meta.json` |
| GPU | not measured | `gpu` in the `.meta.json` |
| share of inputs cut off | not measured | `too_long_share` in the `.meta.json` |
| predict command | not measured | `command` in the `.meta.json` |
| score command | not measured | `command` in `results/lettucedetect.json` |
| code commit | not measured | `git_commit` in both files |

The commands the notebook (`notebooks/01_baseline.ipynb`) is written to run are below. They show
what was planned, not what was run:

```bash
python -m eval.predict --gold data/code_agent_test.jsonl --out /kaggle/working/results/lettucedetect.jsonl
python -m eval.run --gold data/code_agent_test.jsonl --pred /kaggle/working/results/lettucedetect.jsonl --out /kaggle/working/results/lettucedetect.json
```

## 3. Recall by error type

"Answers" is counted from `data/code_agent_test.jsonl`: the number of test answers that contain
at least one span with that label (1,014 of the 2,015 answers have any label). Recall comes
from `by_label` in `results/lettucedetect.json`.

| gold label | answers | span recall | example recall |
|---|---|---|---|
| fabricated_api | 259 | not measured | not measured |
| unrequested_change | 653 | not measured | not measured |
| wrong_implementation | 720 | not measured | not measured |

**What this suggests for Phases 2 and 3:** not measured. This needs the recall values above.
The question to answer then: which error types does the detector miss most, and could a check
that runs the code catch those?

## 4. Examples

Pick these from `results/lettucedetect.jsonl` compared with `data/code_agent_test.jsonl`.

**Five missed errors** (the answer has gold spans, the detector predicted none): not measured.

**Five false alarms** (the answer has no gold spans, the detector predicted at least one):
not measured.

## 5. Limits

- No measured result yet: every score, setting and example above still has to come from the
  run's files.
- The published scores were given by the project owner. Their source and settings (model revision,
  max_length) have not been checked here, so a difference could come from different settings
  rather than a mistake.
- Inputs longer than max_length are cut before prediction, so errors in the cut part cannot be
  found. How many inputs this affects is not measured.
- One model, one test split, one run: there is no error bar.
- Span scores add up characters over all answers, so long answers count for more than short
  ones.
