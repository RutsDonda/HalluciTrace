import json
import sys
from pathlib import Path

import pytest

from eval import predict
from eval.predict import check_resume, count_too_long, done_ids, predict_rows, read_meta


class FakeDetector:
    """Marks the first 3 characters of every answer; token count is the prompt length."""

    def __init__(self, out_path: Path | None = None, fail_on: str | None = None) -> None:
        self.out_path = out_path
        self.fail_on = fail_on
        self.prompts: list[str] = []

    def predict(self, prompt: str, answer: str) -> list[dict]:
        if self.out_path and self.prompts:
            # Every earlier row must already be on disk (written and flushed).
            assert len(self.out_path.read_text(encoding="utf-8").splitlines()) == len(self.prompts)
        if answer == self.fail_on:
            raise RuntimeError("model crashed")
        self.prompts.append(prompt)
        return [{"start": 0, "end": 3, "confidence": 0.9, "text": answer[:3]}]

    def count_tokens(self, prompt: str, answer: str) -> int:
        return len(prompt)


def make_rows(*ids: str) -> list[dict]:
    return [{"id": i, "prompt": f"  prompt {i}\n", "answer": f"answer {i}"} for i in ids]


def read_lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_writes_one_line_per_answer(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    assert predict_rows(make_rows("a", "b"), FakeDetector(out), out) == 2
    assert read_lines(out) == [
        {"id": "a", "spans": [{"start": 0, "end": 3, "confidence": 0.9}], "input_tokens": 11},
        {"id": "b", "spans": [{"start": 0, "end": 3, "confidence": 0.9}], "input_tokens": 11},
    ]


def test_prompt_is_passed_unchanged(tmp_path: Path) -> None:
    detector = FakeDetector()
    rows = make_rows("a")
    predict_rows(rows, detector, tmp_path / "pred.jsonl")
    assert detector.prompts == [rows[0]["prompt"]]


def test_restart_skips_done_ids(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    predict_rows(make_rows("a", "b"), FakeDetector(), out)
    detector = FakeDetector()
    assert predict_rows(make_rows("a", "b", "c"), detector, out) == 1
    assert detector.prompts == ["  prompt c\n"]
    assert [line["id"] for line in read_lines(out)] == ["a", "b", "c"]


def test_crash_keeps_finished_rows_and_names_the_row(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    with pytest.raises(RuntimeError) as error:
        predict_rows(make_rows("a", "b", "c"), FakeDetector(fail_on="answer b"), out)
    assert "while predicting b" in error.value.__notes__
    assert done_ids(out) == {"a"}


def test_half_written_last_line_is_dropped(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    out.write_text('{"id": "a", "spans": []}\n{"id": "b", "sp', encoding="utf-8")
    assert done_ids(out) == {"a"}
    assert out.read_text(encoding="utf-8") == '{"id": "a", "spans": []}\n'


def test_row_with_half_written_line_is_redone(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    predict_rows(make_rows("a", "b"), FakeDetector(), out)
    out.write_bytes(out.read_bytes()[:-10])  # the run was killed while writing "b"
    detector = FakeDetector()
    assert predict_rows(make_rows("a", "b"), detector, out) == 1
    assert detector.prompts == ["  prompt b\n"]
    assert [line["id"] for line in read_lines(out)] == ["a", "b"]


def test_done_ids_without_file(tmp_path: Path) -> None:
    assert done_ids(tmp_path / "missing.jsonl") == set()


def test_count_too_long(tmp_path: Path) -> None:
    out = tmp_path / "pred.jsonl"
    lines = [
        {"id": i, "spans": [], "input_tokens": n} for i, n in [("a", 10), ("b", 11), ("c", 12)]
    ]
    out.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert count_too_long(out, max_length=10) == (2, 3)


SETTINGS = {"model": "m", "model_revision": "abc", "max_length": 8192}


def test_read_meta(tmp_path: Path) -> None:
    meta = tmp_path / "pred.meta.json"
    assert read_meta(meta) == {}
    meta.write_text(json.dumps(SETTINGS), encoding="utf-8")
    assert read_meta(meta) == SETTINGS


def test_resume_with_same_settings_is_allowed() -> None:
    check_resume({**SETTINGS, "status": "running"}, SETTINGS, has_predictions=True)


def test_fresh_run_ignores_old_meta() -> None:
    check_resume({**SETTINGS, "max_length": 512}, SETTINGS, has_predictions=False)


@pytest.mark.parametrize(
    ("key", "old"), [("model_revision", "old-sha"), ("max_length", 4096), ("model", "other")]
)
def test_resume_with_changed_settings_stops(key: str, old: object) -> None:
    with pytest.raises(ValueError, match=f"{key}: {old!r} -> "):
        check_resume({**SETTINGS, key: old}, SETTINGS, has_predictions=True)


def test_resume_without_meta_stops() -> None:
    with pytest.raises(ValueError, match="no .meta.json"):
        check_resume({}, SETTINGS, has_predictions=True)


def run_main(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *extra: str) -> Path:
    gold = tmp_path / "gold.jsonl"
    gold.write_text("".join(json.dumps(r) + "\n" for r in make_rows("a", "b", "c")), "utf-8")
    out = tmp_path / "out" / "pred.jsonl"
    meta = out.with_suffix(".meta.json")

    class CheckingDetector(FakeDetector):
        def predict(self, prompt: str, answer: str) -> list[dict]:
            assert read_meta(meta)["status"] == "running"  # written before predicting
            return super().predict(prompt, answer)

    monkeypatch.setattr(predict, "model_revision", lambda model: "sha-1")
    monkeypatch.setattr(predict, "gpu_name", lambda: "fake GPU")
    monkeypatch.setattr(predict, "version", lambda name: "0.0")
    monkeypatch.setattr(predict, "LettuceDetector", lambda *args: CheckingDetector())
    argv = ["predict.py", "--gold", str(gold), "--out", str(out), "--max-length", "11", *extra]
    monkeypatch.setattr(sys, "argv", argv)
    predict.main()
    return meta


def test_main_writes_meta_and_estimate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    meta = read_meta(run_main(monkeypatch, tmp_path, "--limit", "2"))
    assert meta["status"] == "finished"
    assert meta["model_revision"] == "sha-1"
    assert meta["max_length"] == 11
    assert meta["gpu"] == "fake GPU"
    assert (meta["rows_in_file"], meta["too_long"]) == (2, 0)
    assert {"seconds_total", "seconds_per_row", "versions", "git_commit"} <= meta.keys()
    printed = capsys.readouterr().out
    assert "time per row" in printed
    assert "estimate for all 3 rows" in printed


def test_main_resume_with_other_max_length_stops(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_main(monkeypatch, tmp_path, "--limit", "2")
    with pytest.raises(SystemExit, match="max_length: 11 -> 10"):
        run_main(monkeypatch, tmp_path, "--max-length", "10")


def test_main_resume_with_same_settings_adds_rest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_main(monkeypatch, tmp_path, "--limit", "2")
    meta = read_meta(run_main(monkeypatch, tmp_path))
    assert (meta["rows_in_file"], meta["rows_predicted_this_run"]) == (3, 1)
