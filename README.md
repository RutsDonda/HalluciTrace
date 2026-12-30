# codecheck

codecheck is a tool that checks AI-written Python code and proves each bug it reports. It is being
built in phases; the current phase (Phase 1) builds the evaluation tools: downloading the
benchmark data, computing metrics, running one released hallucination detector and scoring it.

## Install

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
