"""Chỉ số phân loại. Hàm thuần."""

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any


def confusion(pairs: Iterable[tuple[bool, bool]]) -> dict[str, int]:
    """pairs: (nhãn đáng ngờ, phương án có gắn cờ)."""
    names = {(True, True): "tp", (True, False): "fn", (False, True): "fp", (False, False): "tn"}
    counts = Counter(names[pair] for pair in pairs)
    return {name: counts[name] for name in ("tp", "fp", "tn", "fn")}


def _ratio(top: int, bottom: int) -> float | None:
    """None khi mẫu số bằng 0: chỉ số không xác định, không phải bằng 0."""
    return round(top / bottom, 3) if bottom else None


def scores(counts: Mapping[str, int]) -> dict[str, Any]:
    tp, fp, tn, fn = (counts[name] for name in ("tp", "fp", "tn", "fn"))
    return {
        **counts,
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "fpr": _ratio(fp, fp + tn),
    }
