"""Matched-slot checks for the exploratory collection analysis."""

import unittest
from unittest.mock import patch

from replay_gc import sensitivity


class CollectionWindows(unittest.TestCase):
    @patch("replay_gc.WIDTHS", (1, 2))
    def test_match_slots_and_clip_at_boundary(self):
        off = [100, 10, 20, 40, 20]
        on = [200, 90, 60, 30, 20]
        result = sensitivity(off, on, {0})
        self.assertEqual(result["allNs"], 100)
        self.assertEqual(result["markerNs"], 50)
        self.assertEqual(result["before2Ns"], 50)
        self.assertEqual(result["after1Ns"], 20)
        self.assertEqual(result["after2Ns"], -10)

    def test_unmarked_epoch(self):
        self.assertEqual(set(sensitivity([10, 50], [20, 55], set()).values()), {5})
