# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 25A Research Team
"""Union, intersection, and measure for closed real intervals."""
from collections.abc import Iterable
from math import fsum

Interval = tuple[float, float]


def union(intervals: Iterable[Interval]) -> list[Interval]:
    """Return sorted disjoint intervals, merging overlapping or touching spans."""
    merged: list[Interval] = []
    for start, end in sorted(intervals):
        if start > end:
            raise ValueError("interval start must not exceed its end")
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def intersection(left: Iterable[Interval], right: Iterable[Interval]) -> list[Interval]:
    """Return the normalized intersection; a shared endpoint has zero length."""
    a, b = union(left), union(right)
    result = []
    i = j = 0
    while i < len(a) and j < len(b):
        start, end = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if start <= end:
            result.append((start, end))
        if a[i][1] <= b[j][1]:
            i += 1
        else:
            j += 1
    return result


def measure(intervals: Iterable[Interval]) -> float:
    """Measure the union, without double-counting overlapping intervals."""
    return fsum(end - start for start, end in union(intervals))
