"""Span-level and example-level scores for predicted error spans.

Spans are half-open character ranges [start, end) in the answer. Span precision,
recall and F1 add the character totals over all answers first and divide once.
"""

from dataclasses import dataclass

Span = tuple[int, int]


@dataclass(frozen=True)
class Pair:
    """Gold and predicted spans for one answer of the given length."""

    id: str
    gold: list[Span]
    pred: list[Span]
    length: int


def check_spans(spans: list[Span], length: int, where: str) -> None:
    """Raise ValueError unless every span satisfies 0 <= start < end <= length."""
    for start, end in spans:
        if not 0 <= start < end <= length:
            raise ValueError(
                f"{where} span [{start}, {end}) is invalid for an answer of length {length}"
            )


def merge_spans(spans: list[Span]) -> list[Span]:
    """Sort spans and join the ones that overlap or touch, so no character counts twice."""
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def total_length(spans: list[Span]) -> int:
    return sum(end - start for start, end in spans)


def overlap_length(a: list[Span], b: list[Span]) -> int:
    """Count characters in both lists; each list must already be merged."""
    total, i, j = 0, 0, 0
    while i < len(a) and j < len(b):
        total += max(0, min(a[i][1], b[j][1]) - max(a[i][0], b[j][0]))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return total


def divide(numerator: float, denominator: float) -> float:
    """Divide, returning 0.0 when the denominator is zero."""
    return numerator / denominator if denominator else 0.0


def f1(precision: float, recall: float) -> float:
    return divide(2 * precision * recall, precision + recall)


def iou(gold_chars: int, pred_chars: int, shared: int) -> float:
    """Shared characters / characters in either; 1.0 when both are empty."""
    union = gold_chars + pred_chars - shared
    return shared / union if union else 1.0


def score(pairs: list[Pair]) -> dict[str, float]:
    """Return span, example and mean IoU scores over all pairs."""
    shared = gold_chars = pred_chars = 0
    true_pos = gold_pos = pred_pos = 0
    ious = []
    for pair in pairs:
        check_spans(pair.gold, pair.length, f"answer {pair.id}: gold")
        check_spans(pair.pred, pair.length, f"answer {pair.id}: predicted")
        gold, pred = merge_spans(pair.gold), merge_spans(pair.pred)
        g, p, s = total_length(gold), total_length(pred), overlap_length(gold, pred)
        shared, gold_chars, pred_chars = shared + s, gold_chars + g, pred_chars + p
        true_pos += bool(gold) and bool(pred)
        gold_pos += bool(gold)
        pred_pos += bool(pred)
        ious.append(iou(g, p, s))

    span_p, span_r = divide(shared, pred_chars), divide(shared, gold_chars)
    example_p, example_r = divide(true_pos, pred_pos), divide(true_pos, gold_pos)
    return {
        "span_precision": span_p,
        "span_recall": span_r,
        "span_f1": f1(span_p, span_r),
        "example_precision": example_p,
        "example_recall": example_r,
        "example_f1": f1(example_p, example_r),
        "mean_iou": divide(sum(ious), len(ious)),
    }
