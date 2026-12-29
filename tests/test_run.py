import json
import sys
from pathlib import Path

import pytest

from eval.run import label_scores, main, parse_predictions, select_ids


def gold_row(row_id: str, labels: list[tuple[int, int, str]], answer: str = "x" * 50) -> dict:
    spans = [{"start": s, "end": e, "label": label} for s, e, label in labels]
    return {"id": row_id, "answer": answer, "labels": spans}


def test_parse_predictions() -> None:
    preds = parse_predictions(
        [{"id": "a", "spans": [{"start": 0, "end": 5}]}, {"id": "b", "spans": []}]
    )
    assert preds == {"a": [(0, 5)], "b": []}


def test_parse_predictions_rejects_repeated_id() -> None:
    with pytest.raises(ValueError, match="repeated"):
        parse_predictions([{"id": "a", "spans": []}, {"id": "a", "spans": []}])


@pytest.mark.parametrize(
    "row",
    [
        {"spans": []},
        {"id": "a"},
        {"id": "a", "spans": [{"start": 0}]},
        {"id": "a", "spans": [{"start": "0", "end": 5}]},
    ],
)
def test_parse_predictions_rejects_bad_format(row: dict) -> None:
    with pytest.raises(TypeError):
        parse_predictions([row])


def test_select_ids_complete() -> None:
    assert select_ids(["a", "b"], {"a": [], "b": []}, allow_partial=False) == ["a", "b"]


def test_select_ids_missing_fails() -> None:
    with pytest.raises(ValueError, match="missing"):
        select_ids(["a", "b"], {"a": []}, allow_partial=False)


def test_select_ids_unknown_fails_even_when_partial() -> None:
    with pytest.raises(ValueError, match="unknown"):
        select_ids(["a"], {"a": [], "z": []}, allow_partial=True)


def test_select_ids_partial_skips_missing_rows() -> None:
    assert select_ids(["a", "b", "c"], {"c": [], "a": []}, allow_partial=True) == ["a", "c"]


def test_label_scores() -> None:
    rows = [
        gold_row("a", [(0, 10, "api"), (20, 30, "logic")]),
        gold_row("b", [(0, 10, "api")]),
        gold_row("c", []),
    ]
    preds = {"a": [(0, 10)], "b": [], "c": [(0, 5)]}
    scores = label_scores(rows, preds)
    assert scores["api"] == {"answers": 2, "span_recall": 0.5, "example_recall": 0.5}
    assert scores["logic"] == {"answers": 1, "span_recall": 0.0, "example_recall": 1.0}


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def run_main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, preds: list[dict], *extra: str
) -> Path:
    write_jsonl(tmp_path / "gold.jsonl", [gold_row("a", [(0, 10, "api")]), gold_row("b", [])])
    write_jsonl(tmp_path / "pred.jsonl", preds)
    out = tmp_path / "out" / "scores.json"
    argv = [
        "run.py",
        "--gold",
        str(tmp_path / "gold.jsonl"),
        "--pred",
        str(tmp_path / "pred.jsonl"),
    ]
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(out), *extra])
    main()
    return out


def test_main_writes_scores(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    preds = [{"id": "a", "spans": [{"start": 0, "end": 10}]}, {"id": "b", "spans": []}]
    result = json.loads(run_main(monkeypatch, tmp_path, preds).read_text(encoding="utf-8"))
    assert result["scores"]["span_f1"] == 1.0
    assert result["rows"] == 2
    assert result["partial"] is False
    assert result["by_label"]["api"]["span_recall"] == 1.0
    assert result["command"].startswith("python -m eval.run --gold ")
    assert {"date", "git_commit"} <= result.keys()
    assert "span_f1" in capsys.readouterr().out


def test_main_partial_warns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    preds = [{"id": "a", "spans": [{"start": 0, "end": 10}]}]
    result = json.loads(
        run_main(monkeypatch, tmp_path, preds, "--allow-partial").read_text(encoding="utf-8")
    )
    assert result["rows"] == 1
    assert result["partial"] is True
    assert "WARNING" in capsys.readouterr().out


def test_main_missing_prediction_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="missing"):
        run_main(monkeypatch, tmp_path, [{"id": "a", "spans": []}])
