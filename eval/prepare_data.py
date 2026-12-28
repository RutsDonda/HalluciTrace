"""Download the code-agent subset of the LettuceDetect code hallucination dataset.

Writes data/code_agent_{split}.jsonl and data/manifest.json, validates every
label span and prints per-split statistics.

Usage: python -m eval.prepare_data [--revision REV] [--out-dir data]
"""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ID = "KRLabsOrg/lettucedetect-code-hallucination"
SUBSET = "lettucedetect-code-agent"
SPLITS = ("train", "validation", "test")
EXPECTED_ROWS = {"train": 16319, "validation": 190, "test": 2015}

Row = dict[str, Any]


def find_bad_labels(row: Row) -> list[str]:
    """Return one message per label span that is not 0 <= start < end <= len(answer)."""
    length = len(row["answer"])
    return [
        f"label {i}: start={span['start']} end={span['end']} answer length={length}"
        for i, span in enumerate(row["labels"])
        if not 0 <= span["start"] < span["end"] <= length
    ]


def prepare_rows(rows: list[Row], split: str) -> list[Row]:
    """Add an id of the form "{split}-{n}" and parse the metadata JSON string."""
    return [
        {"id": f"{split}-{n}", **row, "metadata": json.loads(row["metadata"])}
        for n, row in enumerate(rows)
    ]


def split_stats(rows: list[Row]) -> dict[str, Any]:
    """Count rows, clean and hallucinated answers, spans per answer, labels and categories."""
    spans = [span for row in rows for span in row["labels"]]
    clean = sum(1 for row in rows if not row["labels"])
    return {
        "rows": len(rows),
        "clean": clean,
        "with_errors": len(rows) - clean,
        "spans_per_answer": dict(sorted(Counter(len(row["labels"]) for row in rows).items())),
        "labels": dict(Counter(span["label"] for span in spans).most_common()),
        "categories": dict(Counter(span["category"] for span in spans).most_common()),
    }


def count_warnings(actual: dict[str, int], expected: dict[str, int]) -> list[str]:
    """Return a warning for every split whose row count differs from the expected one."""
    return [
        f"WARNING: {split} has {actual.get(split)} rows, expected {count}"
        for split, count in expected.items()
        if actual.get(split) != count
    ]


def resolve_revision(revision: str) -> str:
    """Turn a branch, tag or commit into the exact dataset commit hash."""
    from huggingface_hub import HfApi  # installed with the "data" extra

    return HfApi().dataset_info(REPO_ID, revision=revision).sha


def load_split(split: str, commit: str) -> list[Row]:
    """Download one split at a fixed commit and keep only the code-agent rows."""
    from datasets import load_dataset  # installed with the "data" extra

    dataset = load_dataset(REPO_ID, split=split, revision=commit)
    return [dict(row) for row in dataset.filter(lambda row: row["dataset"] == SUBSET)]


def write_jsonl(rows: list[Row], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def report_bad_labels(rows: list[Row]) -> None:
    bad = [(row["id"], errors) for row in rows if (errors := find_bad_labels(row))]
    print(f"  bad label rows: {len(bad)}")
    for row_id, errors in bad:
        print(f"    {row_id}: {'; '.join(errors)}")


def print_stats(split: str, stats: dict[str, Any]) -> None:
    print(f"[{split}]")
    for key, value in stats.items():
        print(f"  {key}: {value}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--revision", default="main", help="dataset branch, tag or commit")
    parser.add_argument("--out-dir", type=Path, default=Path("data"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    commit = resolve_revision(args.revision)
    print(f"{REPO_ID} @ {commit} (requested: {args.revision})")

    counts: dict[str, int] = {}
    for split in SPLITS:
        rows = prepare_rows(load_split(split, commit), split)
        write_jsonl(rows, args.out_dir / f"code_agent_{split}.jsonl")
        counts[split] = len(rows)
        print_stats(split, split_stats(rows))
        report_bad_labels(rows)

    manifest = {"repo_id": REPO_ID, "subset": SUBSET, "revision": commit, "rows": counts}
    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for warning in count_warnings(counts, EXPECTED_ROWS):
        print(warning)


if __name__ == "__main__":
    main()
