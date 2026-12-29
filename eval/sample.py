"""Pick 50 training rows and render them as one HTML page for manual review.

Writes data/sample.html (25 rows with errors spread across label types, 25 clean)
and notes/labels.md (a table to fill in by hand; never overwritten). When the notes
table already exists, its answers are shown on the page under each row.

Usage: python -m eval.sample [--seed 42] [--data-dir data] [--notes notes/labels.md]
"""

import argparse
import json
import random
from collections import defaultdict
from html import escape
from pathlib import Path
from typing import Any

N_ERRORS = 25
N_CLEAN = 25
NOTE_COLUMNS = ("Do I agree?", "What is wrong in my own words", "Could a simple tool catch it?")

Row = dict[str, Any]
Notes = dict[str, list[str]]

STYLE = """
body { font-family: sans-serif; max-width: 1100px; margin: 0 auto; padding: 16px; }
section { border-top: 2px solid #999; padding: 12px 0; }
pre { background: #f6f6f6; padding: 8px; overflow-x: auto; white-space: pre; }
mark { background: #ffd54f; outline: 1px solid #c49000; }
mark.fabricated_api { background: #ff9e9e; }
mark.wrong_implementation { background: #ffd54f; }
mark.unrequested_change { background: #a5d6ff; }
.notes { background: #eef7ee; border-left: 4px solid #4caf50; padding: 8px; }
"""


def primary_label(row: Row) -> str:
    """Return the label of the first span, or "clean" when the answer has no spans."""
    return row["labels"][0]["label"] if row["labels"] else "clean"


def pick_sample(rows: list[Row], seed: int) -> list[Row]:
    """Pick N_ERRORS rows spread evenly over primary labels, then N_CLEAN clean rows."""
    rng = random.Random(seed)
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[primary_label(row)].append(row)
    clean = groups.pop("clean")
    labels = sorted(groups)
    picked = []
    for i, label in enumerate(labels):
        quota = N_ERRORS // len(labels) + (i < N_ERRORS % len(labels))
        picked += rng.sample(groups[label], quota)
    return picked + rng.sample(clean, N_CLEAN)


def highlight(answer: str, spans: list[Row]) -> str:
    """Escape the answer and wrap each span's exact characters in a <mark> tag."""
    parts = []
    pos = 0
    for span in sorted(spans, key=lambda s: s["start"]):
        start, end = span["start"], span["end"]
        if start < pos:
            raise ValueError(f"span {start}-{end} overlaps the previous span")
        title = f"{span['label']} / {span['category']} / {span['subcategory']}"
        parts.append(escape(answer[pos:start]))
        parts.append(
            f'<mark class="{escape(span["label"])}" title="{escape(title)}">'
            f"{escape(answer[start:end])}</mark>"
        )
        pos = end
    parts.append(escape(answer[pos:]))
    return "".join(parts)


def distinct(row: Row, key: str) -> str:
    """Join the distinct values of one span field, or "none (clean)" for a clean row."""
    return ", ".join(sorted({span[key] for span in row["labels"]})) or "none (clean)"


def parse_notes(text: str) -> Notes:
    """Map each id in the notes table to its three answers, skipping the header rows."""
    notes = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) == 4 and cells[0] not in ("id", "---"):
            notes[cells[0]] = cells[1:]
    return notes


def render_notes(answers: list[str] | None) -> str:
    """Show the notes answers for one row, or nothing when they are all empty."""
    if not answers or not any(answers):
        return ""
    lines = "<br>\n".join(
        f"<b>{escape(column)}</b> {escape(answer)}" for column, answer in zip(NOTE_COLUMNS, answers)
    )
    return f'<div class="notes">\n{lines}\n</div>\n'


def render_row(row: Row, answers: list[str] | None = None) -> str:
    # The parser drops one newline right after <pre>, so add one to keep a leading newline.
    return f"""<section>
<h2>{escape(row["id"])}</h2>
<p><b>Label type:</b> {escape(distinct(row, "label"))}<br>
<b>Category:</b> {escape(distinct(row, "category"))}</p>
{render_notes(answers)}<h3>Question</h3>
<pre>
{escape(row["question"])}</pre>
<h3>Answer</h3>
<pre>
{highlight(row["answer"], row["labels"])}</pre>
<details><summary>Context ({len(row["context"])} characters)</summary>
<pre>
{escape(row["context"])}</pre>
</details>
</section>"""


def render_page(rows: list[Row], notes: Notes) -> str:
    body = "\n".join(render_row(row, notes.get(row["id"])) for row in rows)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Code-agent sample</title>
<style>{STYLE}</style>
</head>
<body>
<h1>Code-agent sample: {len(rows)} training rows</h1>
<p>Colours: <mark class="fabricated_api">fabricated_api</mark>
<mark class="wrong_implementation">wrong_implementation</mark>
<mark class="unrequested_change">unrequested_change</mark>. Hover a highlight for details.</p>
{body}
</body>
</html>
"""


def notes_table(ids: list[str]) -> str:
    header = f"| id | {' | '.join(NOTE_COLUMNS)} |\n|---|---|---|---|\n"
    return "# Label review\n\n" + header + "".join(f"| {i} | | | |\n" for i in ids)


def read_jsonl(path: Path) -> list[Row]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--notes", type=Path, default=Path("notes/labels.md"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = pick_sample(read_jsonl(args.data_dir / "code_agent_train.jsonl"), args.seed)

    if args.notes.exists():
        notes = parse_notes(args.notes.read_text(encoding="utf-8"))
        print(f"read notes for {len(notes)} ids from {args.notes} (kept unchanged)")
    else:
        notes = {}
        args.notes.parent.mkdir(parents=True, exist_ok=True)
        args.notes.write_text(notes_table([row["id"] for row in rows]), encoding="utf-8")
        print(f"wrote {args.notes}")

    html_path = args.data_dir / "sample.html"
    # newline="" stops Windows from turning "\n" into "\r\n".
    html_path.write_text(render_page(rows, notes), encoding="utf-8", newline="")
    print(f"wrote {html_path} ({len(rows)} rows, seed {args.seed})")


if __name__ == "__main__":
    main()
