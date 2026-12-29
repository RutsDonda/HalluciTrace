"""Run a LettuceDetect model on every answer and write one prediction line per answer.

Each line is {"id", "spans": [{"start", "end", "confidence"}], "input_tokens"} and is
flushed at once, so a restarted run skips finished ids and redoes a half-written last
line. Settings and timings go to the same path with .meta.json; a resume stops if the
model, its revision or max_length changed.

Usage: python -m eval.predict --gold data/code_agent_test.jsonl --out results/NAME.jsonl
           [--model ID] [--max-length 8192] [--limit 20]
"""

import argparse
import json
import platform
import shlex
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, Protocol

from eval.run import git_commit
from eval.sample import read_jsonl

MODEL = "KRLabsOrg/lettucedect-v2-mmbert-base"
RESUME_KEYS = ("model", "model_revision", "max_length")
LIBRARIES = ("lettucedetect", "torch", "transformers", "huggingface_hub")

Row = dict[str, Any]


class Detector(Protocol):
    def predict(self, prompt: str, answer: str) -> list[Row]: ...

    def count_tokens(self, prompt: str, answer: str) -> int: ...


class LettuceDetector:
    """lettucedetect's HallucinationDetector; calls checked against version 0.2.3."""

    def __init__(self, model: str, revision: str, max_length: int) -> None:
        from lettucedetect.models.inference import HallucinationDetector  # "eval" extra

        # Extra keyword arguments reach from_pretrained, which pins the model revision.
        self.detector = HallucinationDetector(
            method="transformer", model_path=model, max_length=max_length, revision=revision
        )
        self.tokenizer = self.detector.detector.tokenizer

    def predict(self, prompt: str, answer: str) -> list[Row]:
        return self.detector.predict_prompt(prompt, answer, output_format="spans")

    def count_tokens(self, prompt: str, answer: str) -> int:
        # The same count predict_prompt compares with max_length before truncating the prompt.
        return len(self.tokenizer(prompt, answer, add_special_tokens=True)["input_ids"])


def drop_partial_line(path: Path) -> None:
    """Cut off a last line that a killed run left half-written."""
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        path.write_bytes(data[: data.rfind(b"\n") + 1])


def done_ids(path: Path) -> set[str]:
    """Return the ids already in the output file, after dropping a half-written line."""
    if not path.exists():
        return set()
    drop_partial_line(path)
    return {line["id"] for line in read_jsonl(path)}


def to_line(row_id: str, spans: list[Row], input_tokens: int) -> Row:
    keep = [{"start": s["start"], "end": s["end"], "confidence": s["confidence"]} for s in spans]
    return {"id": row_id, "spans": keep, "input_tokens": input_tokens}


def predict_rows(rows: list[Row], detector: Detector, out_path: Path) -> int:
    """Append one flushed line per row not yet in out_path; return how many were added."""
    done = done_ids(out_path)
    todo = [row for row in rows if row["id"] not in done]
    print(f"{len(rows) - len(todo)} rows already done, {len(todo)} to predict")
    with out_path.open("a", encoding="utf-8") as f:
        for n, row in enumerate(todo, start=1):
            try:
                spans = detector.predict(row["prompt"], row["answer"])
            except Exception as e:
                e.add_note(f"while predicting {row['id']}")
                raise
            tokens = detector.count_tokens(row["prompt"], row["answer"])
            f.write(json.dumps(to_line(row["id"], spans, tokens)) + "\n")
            f.flush()
            if n % 100 == 0:
                print(f"  {n}/{len(todo)}")
    return len(todo)


def count_too_long(path: Path, max_length: int) -> tuple[int, int]:
    """Return (inputs longer than max_length, all inputs) over the whole output file."""
    lines = read_jsonl(path)
    return sum(line["input_tokens"] > max_length for line in lines), len(lines)


def read_meta(path: Path) -> Row:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check_resume(previous: Row, settings: Row, has_predictions: bool) -> None:
    """Raise ValueError if existing predictions were made with other settings."""
    if not has_predictions:
        return
    if not previous:
        raise ValueError("the output file has predictions but no .meta.json to check them")
    changed = [
        f"{key}: {previous.get(key)!r} -> {settings[key]!r}"
        for key in RESUME_KEYS
        if previous.get(key) != settings[key]
    ]
    if changed:
        raise ValueError(f"settings changed since the last run ({'; '.join(changed)})")


def model_revision(model: str) -> str:
    """Return the commit hash of the model's main branch on the Hugging Face Hub."""
    from huggingface_hub import HfApi  # installed with lettucedetect

    return HfApi().model_info(model).sha


def gpu_name() -> str:
    import torch  # installed with lettucedetect

    return torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none (CPU)"


def write_meta(path: Path, meta: Row) -> None:
    path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--max-length", type=int, default=8192)
    parser.add_argument("--limit", type=int, help="only the first N rows, for trial runs")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    all_rows = read_jsonl(args.gold)
    rows = all_rows[: args.limit]
    meta_path = args.out.with_suffix(".meta.json")
    settings = {
        "model": args.model,
        "model_revision": model_revision(args.model),
        "max_length": args.max_length,
    }
    print(f"{args.model} @ {settings['model_revision']}")

    previous = read_meta(meta_path)
    try:
        check_resume(previous, settings, has_predictions=bool(done_ids(args.out)))
    except ValueError as e:
        raise SystemExit(f"error: {e}; use a new --out file") from e

    args.out.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        **settings,
        "status": "running",
        "gold": str(args.gold),
        "limit": args.limit,
        "versions": {name: version(name) for name in LIBRARIES},
        "python": platform.python_version(),
        "gpu": gpu_name(),
        "command": shlex.join(["python", "-m", "eval.predict", *sys.argv[1:]]),
        "git_commit": git_commit(),
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    write_meta(meta_path, meta)

    start = time.perf_counter()
    detector = LettuceDetector(args.model, settings["model_revision"], args.max_length)
    loaded = time.perf_counter()
    added = predict_rows(rows, detector, args.out)
    end = time.perf_counter()

    too_long, total = count_too_long(args.out, args.max_length)
    share = too_long / total if total else 0.0
    print(f"inputs longer than max_length {args.max_length}: {too_long} of {total} ({share:.1%})")
    per_row = (end - loaded) / added if added else 0.0
    if added:
        print(f"time per row: {per_row:.2f} s")
        print(f"estimate for all {len(all_rows)} rows: {per_row * len(all_rows) / 60:.1f} min")

    previous_seconds = previous.get("predict_seconds_all_runs", 0.0) if previous else 0.0
    meta |= {
        "status": "finished",
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "rows_in_file": total,
        "rows_predicted_this_run": added,
        "too_long": too_long,
        "too_long_share": share,
        "seconds_load_model": loaded - start,
        "seconds_predict": end - loaded,
        "seconds_total": end - start,
        "seconds_per_row": per_row,
        "predict_seconds_all_runs": previous_seconds + (end - loaded),
    }
    write_meta(meta_path, meta)
    print(f"wrote {args.out} and {meta_path}")


if __name__ == "__main__":
    main()
