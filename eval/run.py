"""Score a predictions file against the gold labels.

Each prediction line is {"id": "...", "spans": [{"start": 0, "end": 5}]}. Every gold id
needs exactly one prediction; --allow-partial scores only the ids that have one.

Usage: python -m eval.run --gold data/code_agent_test.jsonl --pred results/NAME.jsonl
           --out results/NAME.json [--allow-partial]
"""

import argparse
import json
import shlex
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.metrics import Pair, Span, score
from eval.sample import read_jsonl

Row = dict[str, Any]
Predictions = dict[str, list[Span]]


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_spans(row_id: str, spans: list[Any]) -> list[Span]:
    for span in spans:
        if not (isinstance(span, dict) and is_int(span.get("start")) and is_int(span.get("end"))):
            raise TypeError(f"prediction {row_id}: each span needs integer 'start' and 'end'")
    return [(span["start"], span["end"]) for span in spans]


def parse_predictions(rows: list[Row]) -> Predictions:
    """Map id -> spans, rejecting bad lines and repeated ids."""
    preds: Predictions = {}
    for n, row in enumerate(rows, start=1):
        if not (isinstance(row.get("id"), str) and isinstance(row.get("spans"), list)):
            raise TypeError(f"prediction line {n}: needs a string 'id' and a list 'spans'")
        if row["id"] in preds:
            raise ValueError(f"prediction line {n}: repeated id {row['id']}")
        preds[row["id"]] = parse_spans(row["id"], row["spans"])
    return preds


def preview(ids: list[str]) -> str:
    shown = ", ".join(ids[:5])
    return f"{len(ids)} ({shown}{', ...' if len(ids) > 5 else ''})"


def select_ids(gold_ids: list[str], preds: Predictions, allow_partial: bool) -> list[str]:
    """Return the gold ids to score; fail on unknown ids, and on missing ones unless partial."""
    known = set(gold_ids)
    unknown = [row_id for row_id in preds if row_id not in known]
    if unknown:
        raise ValueError(f"unknown prediction ids: {preview(unknown)}")
    missing = [row_id for row_id in gold_ids if row_id not in preds]
    if missing and not allow_partial:
        raise ValueError(
            f"missing predictions: {preview(missing)} (use --allow-partial for trials)"
        )
    return [row_id for row_id in gold_ids if row_id in preds]


def gold_spans(row: Row, label: str | None = None) -> list[Span]:
    """Return the row's gold spans, optionally only those with the given label."""
    return [(s["start"], s["end"]) for s in row["labels"] if label in (None, s["label"])]


def make_pair(row: Row, preds: Predictions, label: str | None = None) -> Pair:
    return Pair(row["id"], gold_spans(row, label), preds[row["id"]], len(row["answer"]))


def label_scores(rows: list[Row], preds: Predictions) -> dict[str, dict[str, float]]:
    """Span and example recall over the answers that contain each gold label."""
    counts = Counter(label for row in rows for label in {s["label"] for s in row["labels"]})
    result = {}
    for label in sorted(counts):
        pairs = [make_pair(row, preds, label) for row in rows if gold_spans(row, label)]
        scores = score(pairs)
        result[label] = {
            "answers": len(pairs),
            "span_recall": scores["span_recall"],
            "example_recall": scores["example_recall"],
        }
    return result


def format_table(scores: dict[str, float], by_label: dict[str, dict[str, float]]) -> str:
    lines = [f"{'metric':<20}{'all rows':>10}"]
    lines += [f"{name:<20}{value:>10.4f}" for name, value in scores.items()]
    lines += ["", f"{'gold label':<24}{'answers':>8}{'span_recall':>14}{'example_recall':>16}"]
    lines += [
        f"{label:<24}{s['answers']:>8}{s['span_recall']:>14.4f}{s['example_recall']:>16.4f}"
        for label, s in by_label.items()
    ]
    return "\n".join(lines)


def git_commit() -> str:
    """Return the current commit hash, marked "-dirty" with uncommitted changes."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return commit + ("-dirty" if status.strip() else "")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-partial", action="store_true", help="score only predicted ids")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    gold_rows = read_jsonl(args.gold)
    try:
        preds = parse_predictions(read_jsonl(args.pred))
        ids = set(select_ids([row["id"] for row in gold_rows], preds, args.allow_partial))
        rows = [row for row in gold_rows if row["id"] in ids]
        scores = score([make_pair(row, preds) for row in rows])
        by_label = label_scores(rows, preds)
    except (TypeError, ValueError) as e:
        raise SystemExit(f"error: {e}") from e

    if len(rows) < len(gold_rows):
        print(
            f"WARNING: --allow-partial: scoring only {len(rows)} of {len(gold_rows)} rows. "
            "These scores are NOT comparable to a full run."
        )
    print(f"rows scored: {len(rows)} of {len(gold_rows)}\n")
    print(format_table(scores, by_label))

    result = {
        "scores": scores,
        "by_label": by_label,
        "rows": len(rows),
        "gold_rows": len(gold_rows),
        "partial": len(rows) < len(gold_rows),
        "command": shlex.join(["python", "-m", "eval.run", *sys.argv[1:]]),
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
