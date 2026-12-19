import json
import unittest

from tapedeck import panel, report

ROWS = [
    {
        "fingerprint": "a",
        "ts": "2026-12-19T10:00:00Z",
        "model": "qwen3.5:9b-64k",
        "tokens_in": 100,
        "tokens_out": 40,
        "usage_kind": "measured",
        "cost_usd": 0.0,
        "cost_kind": "measured",
        "session": "evening",
    },
    {
        "fingerprint": "b",
        "ts": "2026-12-19T11:00:00Z",
        "model": "gpt-4o-mini",
        "tokens_in": 1000000,
        "tokens_out": 0,
        "usage_kind": "measured",
        "cost_usd": 0.15,
        "cost_kind": "estimated",
        "session": "evening",
    },
    {
        "fingerprint": "c",
        "ts": "2026-12-20T09:00:00Z",
        "model": "mystery:70b",
        "tokens_in": None,
        "tokens_out": None,
        "usage_kind": "absent",
        "cost_usd": None,
        "cost_kind": "unpriced",
        "session": "morning",
    },
]


class Summary(unittest.TestCase):
    def test_measured_and_estimated_are_not_blended(self):
        summary = report.summarise(ROWS)
        self.assertAlmostEqual(summary["cost_measured"], 0.0)
        self.assertAlmostEqual(summary["cost_estimated"], 0.15)
        self.assertEqual(summary["unpriced"], 1)
        self.assertEqual(summary["no_usage"], 1)

    def test_days_are_ordered_and_complete(self):
        summary = report.summarise(ROWS)
        self.assertEqual([item["name"] for item in summary["days"]], ["2026-12-19", "2026-12-20"])

    def test_models_carry_their_own_numbers(self):
        summary = report.summarise(ROWS)
        by_name = {item["name"]: item for item in summary["models"]}
        self.assertEqual(by_name["qwen3.5:9b-64k"]["exchanges"], 1)
        self.assertEqual(by_name["gpt-4o-mini"]["cost_estimated"], 0.15)

    def test_text_report_states_the_split(self):
        text = report.render_text(report.summarise(ROWS), "unit")
        self.assertIn("cost: $0.0000 measured, $0.1500 estimated, 1 unpriced, 0 without usage", text)
        self.assertIn("usage: 2 measured, 0 partial, 1 absent", text)


class Panel(unittest.TestCase):
    def test_two_renders_are_byte_identical(self):
        summary = report.summarise(ROWS)
        first = panel.render(summary, {"label": "unit", "upstream": "http://127.0.0.1:11434"})
        second = panel.render(summary, {"label": "unit", "upstream": "http://127.0.0.1:11434"})
        self.assertEqual(first.encode("utf-8"), second.encode("utf-8"))

    def test_row_order_does_not_change_the_page(self):
        forward = panel.render(report.summarise(ROWS), {"label": "unit"})
        backward = panel.render(report.summarise(list(reversed(ROWS))), {"label": "unit"})
        self.assertEqual(forward, backward)

    def test_page_is_self_contained(self):
        document = panel.render(report.summarise(ROWS), {"label": "unit"})
        self.assertNotIn("<script", document)
        self.assertNotIn("<link", document)
        self.assertNotIn(" src=", document)
        self.assertIn("tapedeck", document)


if __name__ == "__main__":
    unittest.main()
