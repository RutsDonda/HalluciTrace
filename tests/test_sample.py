import pytest

from eval.sample import (
    N_CLEAN,
    N_ERRORS,
    highlight,
    notes_table,
    parse_notes,
    pick_sample,
    render_row,
)


def span(start: int, end: int, label: str = "fabricated_api") -> dict:
    return {"start": start, "end": end, "label": label, "category": "c", "subcategory": "s"}


def mark(text: str, label: str = "fabricated_api") -> str:
    return f'<mark class="{label}" title="{label} / c / s">{text}</mark>'


def test_span_at_start() -> None:
    assert highlight("abcdef", [span(0, 3)]) == mark("abc") + "def"


def test_span_at_end() -> None:
    assert highlight("abcdef", [span(3, 6)]) == "abc" + mark("def")


def test_span_across_line_break() -> None:
    assert highlight("ab\ncd\nef", [span(1, 4)]) == "a" + mark("b\nc") + "d\nef"


def test_two_spans_in_one_answer() -> None:
    spans = [span(4, 6, "wrong"), span(0, 2)]
    assert highlight("abcdefg", spans) == mark("ab") + "cd" + mark("ef", "wrong") + "g"


def test_text_is_escaped_and_whitespace_kept() -> None:
    answer = "<a>&  \t\n</a>"
    assert highlight(answer, [span(0, 3)]) == mark("&lt;a&gt;") + "&amp;  \t\n&lt;/a&gt;"


def test_overlapping_spans_are_rejected() -> None:
    with pytest.raises(ValueError):
        highlight("abcdef", [span(0, 3), span(2, 5)])


def test_render_row_keeps_leading_newline() -> None:
    row = {"id": "t-0", "question": "q", "answer": "\nx", "context": "c", "labels": []}
    assert "<pre>\n\nx</pre>" in render_row(row)


def make_rows() -> list[dict]:
    rows = [{"id": f"clean-{i}", "labels": []} for i in range(40)]
    for label in ("a", "b", "c"):
        rows += [{"id": f"{label}-{i}", "labels": [span(0, 1, label)]} for i in range(20)]
    return rows


def test_pick_sample_counts_and_spread() -> None:
    picked = pick_sample(make_rows(), seed=1)
    errors = [row for row in picked if row["labels"]]
    assert len(errors) == N_ERRORS
    assert len(picked) - len(errors) == N_CLEAN
    labels = [row["labels"][0]["label"] for row in errors]
    assert sorted(labels.count(label) for label in "abc") == [8, 8, 9]
    assert len({row["id"] for row in picked}) == len(picked)


def test_pick_sample_is_repeatable() -> None:
    assert pick_sample(make_rows(), seed=1) == pick_sample(make_rows(), seed=1)


def test_notes_table_has_one_empty_row_per_id() -> None:
    table = notes_table(["x-1", "x-2"])
    assert (
        "| id | Do I agree? | What is wrong in my own words | Could a simple tool catch it? |"
        in table
    )
    assert table.endswith("| x-1 | | | |\n| x-2 | | | |\n")


def test_parse_notes_reads_filled_and_empty_rows() -> None:
    text = notes_table(["x-1", "x-2"]).replace("| x-1 | | | |", "| x-1 | yes | bad `api` | yes |")
    assert parse_notes(text) == {"x-1": ["yes", "bad `api`", "yes"], "x-2": ["", "", ""]}


def test_render_row_shows_escaped_notes() -> None:
    row = {"id": "t-0", "question": "q", "answer": "a", "context": "c", "labels": []}
    html = render_row(row, ["partly", "uses <b> wrongly", "no"])
    assert '<div class="notes">' in html
    assert "<b>Do I agree?</b> partly" in html
    assert "uses &lt;b&gt; wrongly" in html


def test_render_row_hides_empty_notes() -> None:
    row = {"id": "t-0", "question": "q", "answer": "a", "context": "c", "labels": []}
    assert 'class="notes"' not in render_row(row, ["", "", ""])
    assert 'class="notes"' not in render_row(row)
