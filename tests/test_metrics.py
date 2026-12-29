import pytest

from eval.metrics import Pair, merge_spans, score

Span = tuple[int, int]


def pair(gold: list[Span], pred: list[Span], length: int = 100) -> Pair:
    return Pair(id="a", gold=gold, pred=pred, length=length)


def approx(value: float) -> object:
    return pytest.approx(value, abs=1e-4)


def test_exact_match() -> None:
    s = score([pair([(10, 20)], [(10, 20)])])
    assert (s["span_precision"], s["span_recall"], s["span_f1"]) == (1.0, 1.0, 1.0)
    assert s["mean_iou"] == 1.0


def test_half_overlap() -> None:
    s = score([pair([(10, 20)], [(15, 25)])])
    assert s["span_precision"] == approx(0.5)
    assert s["span_recall"] == approx(0.5)
    assert s["span_f1"] == approx(0.5)
    assert s["mean_iou"] == approx(1 / 3)


def test_both_empty() -> None:
    s = score([pair([], [])])
    assert s["span_f1"] == 0.0
    assert s["mean_iou"] == 1.0


def test_false_positive_only() -> None:
    s = score([pair([], [(0, 5)])])
    assert s["span_f1"] == 0.0
    assert s["mean_iou"] == 0.0


def test_false_negative_only() -> None:
    s = score([pair([(0, 5)], [])])
    assert s["span_f1"] == 0.0
    assert s["mean_iou"] == 0.0


def test_totals_are_summed_before_dividing() -> None:
    s = score(
        [
            pair([(0, 10)], [(0, 10)]),
            pair([(0, 90)], []),
            pair([], [(0, 10)]),
        ]
    )
    assert s["span_precision"] == approx(0.5)
    assert s["span_recall"] == approx(0.1)
    assert s["span_f1"] == approx(0.1667)
    assert s["example_f1"] == approx(0.5)
    assert s["mean_iou"] == approx(1 / 3)


def test_overlapping_predictions_count_once() -> None:
    s = score([pair([(0, 10)], [(0, 10), (5, 10)])])
    assert (s["span_precision"], s["span_recall"], s["span_f1"]) == (1.0, 1.0, 1.0)


def test_example_precision_and_recall() -> None:
    s = score([pair([(0, 1)], [(5, 6)]), pair([(0, 1)], []), pair([], [])])
    assert s["example_precision"] == 1.0
    assert s["example_recall"] == 0.5


def test_no_answers_gives_zeros() -> None:
    assert set(score([]).values()) == {0.0}


def test_merge_spans() -> None:
    assert merge_spans([(5, 8), (0, 3), (2, 4), (8, 9)]) == [(0, 4), (5, 9)]


@pytest.mark.parametrize("bad", [(5, 5), (6, 5), (-1, 3), (0, 101)])
def test_invalid_predicted_span_raises(bad: Span) -> None:
    with pytest.raises(ValueError, match=r"answer a: predicted span \["):
        score([pair([], [bad])])


def test_invalid_gold_span_raises() -> None:
    with pytest.raises(ValueError, match=r"answer a: gold span \[0, 101\) .* length 100"):
        score([pair([(0, 101)], [])])
