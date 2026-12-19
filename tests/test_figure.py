"""The figure must fit its own canvas — a clipped footnote is a defect, not a style."""

import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIGURE = os.path.join(HERE, "docs", "replay.svg")


class FigureFits(unittest.TestCase):
    def setUp(self):
        with open(FIGURE, "r", encoding="utf-8") as fh:
            self.svg = fh.read()
        match = re.search(r'viewBox="0 0 (\d+) (\d+)"', self.svg)
        self.assertIsNotNone(match, "figure has no viewBox")
        self.width = int(match.group(1))
        self.height = int(match.group(2))

    def test_every_text_baseline_has_room_below_it(self):
        worst = 0
        for match in re.finditer(r'<text[^>]* y="(\d+)"', self.svg):
            worst = max(worst, int(match.group(1)))
        self.assertGreater(worst, 0, "no text found")
        self.assertLessEqual(worst + 12, self.height, "the bottom text is clipped by the canvas")

    def test_nothing_sits_past_the_right_edge(self):
        worst = 0
        for match in re.finditer(r'<rect[^>]* x="(\d+)"[^>]* width="(\d+)"', self.svg):
            worst = max(worst, int(match.group(1)) + int(match.group(2)))
        self.assertLessEqual(worst, self.width, "a box overflows the canvas")

    def test_the_cards_share_the_flow_left_margin(self):
        xs = sorted(set(int(m.group(1)) for m in re.finditer(r'<rect[^>]* x="(\d+)"', self.svg)))
        self.assertTrue(xs)
        self.assertEqual(min(xs), 32, "first element is not on the left margin")


if __name__ == "__main__":
    unittest.main()
