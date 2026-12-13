# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 25A Research Team
import unittest

from src.intervals import intersection, measure, union


class IntervalTests(unittest.TestCase):
    def test_overlapping_nested_and_touching_intervals(self):
        spans = [(4, 6), (-1, 1), (0, 0.5), (1, 2), (5, 7)]
        self.assertEqual(union(spans), [(-1, 2), (4, 7)])
        self.assertEqual(measure(spans), 6)

    def test_intersection_retains_shared_endpoints(self):
        a, b = [(0, 1), (3, 7)], [(1, 5), (6, 8)]
        self.assertEqual(intersection(a, b), [(1, 1), (3, 5), (6, 7)])
        self.assertEqual(measure(intersection(a, b)), 3)
        self.assertEqual(intersection([], b), [])

    def test_negative_intervals_and_reversed_endpoints(self):
        self.assertEqual(measure([(-9, -6), (-8, -7)]), 3)
        with self.assertRaises(ValueError):
            union([(3, 2)])
