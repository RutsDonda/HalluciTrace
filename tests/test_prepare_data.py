import json

from eval.prepare_data import count_warnings, find_bad_labels, prepare_rows, split_stats


def make_row(answer: str, labels: list[dict]) -> dict:
    return {"answer": answer, "labels": labels, "metadata": json.dumps({"model": "m"})}


def span(start: int, end: int, label: str = "fabricated_api", category: str = "ref") -> dict:
    return {"start": start, "end": end, "label": label, "category": category, "subcategory": "x"}


def test_valid_spans_have_no_errors() -> None:
    row = make_row("abcdef", [span(0, 3), span(3, 6)])
    assert find_bad_labels(row) == []


def test_clean_answer_has_no_errors() -> None:
    assert find_bad_labels(make_row("abc", [])) == []


def test_bad_spans_are_reported() -> None:
    row = make_row("abc", [span(-1, 2), span(2, 2), span(2, 1), span(1, 4), span(0, 3)])
    errors = find_bad_labels(row)
    assert len(errors) == 4
    assert errors[0].startswith("label 0:")
    assert errors[3] == "label 3: start=1 end=4 answer length=3"


def test_prepare_rows_adds_ids_and_parses_metadata() -> None:
    rows = prepare_rows([make_row("a", []), make_row("b", [])], "test")
    assert [row["id"] for row in rows] == ["test-0", "test-1"]
    assert rows[0]["metadata"] == {"model": "m"}
    assert rows[1]["answer"] == "b"


def test_split_stats_counts() -> None:
    rows = [
        make_row("clean", []),
        make_row("one error", [span(0, 3, "fabricated_api", "ref")]),
        make_row("two errors", [span(0, 3, "fabricated_api", "ref"), span(4, 6, "wrong", "logic")]),
    ]
    stats = split_stats(rows)
    assert stats["rows"] == 3
    assert stats["clean"] == 1
    assert stats["with_errors"] == 2
    assert stats["spans_per_answer"] == {0: 1, 1: 1, 2: 1}
    assert stats["labels"] == {"fabricated_api": 2, "wrong": 1}
    assert stats["categories"] == {"ref": 2, "logic": 1}


def test_split_stats_empty() -> None:
    stats = split_stats([])
    assert stats["rows"] == 0
    assert stats["labels"] == {}


def test_count_warnings() -> None:
    expected = {"train": 10, "test": 5}
    assert count_warnings({"train": 10, "test": 5}, expected) == []
    assert count_warnings({"train": 9, "test": 5}, expected) == [
        "WARNING: train has 9 rows, expected 10"
    ]
    assert count_warnings({"train": 10}, expected) == ["WARNING: test has None rows, expected 5"]
