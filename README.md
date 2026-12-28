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
