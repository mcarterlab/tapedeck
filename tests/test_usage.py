import json
import unittest

from tapedeck import prices, usage


class Usage(unittest.TestCase):
    def test_openai_usage_is_measured(self):
        body = json.dumps({"usage": {"prompt_tokens": 10, "completion_tokens": 4}}).encode()
        got = usage.extract(body, "application/json")
        self.assertEqual((got["tokens_in"], got["tokens_out"]), (10, 4))
        self.assertEqual(got["usage_kind"], usage.MEASURED)

    def test_ollama_counters_are_usage_too(self):
        body = json.dumps({"prompt_eval_count": 21, "eval_count": 8}).encode()
        got = usage.extract(body, "application/json")
        self.assertEqual((got["tokens_in"], got["tokens_out"]), (21, 8))
        self.assertEqual(got["usage_kind"], usage.MEASURED)

    def test_half_a_usage_block_is_partial_not_estimated(self):
        body = json.dumps({"usage": {"prompt_tokens": 12}}).encode()
        got = usage.extract(body, "application/json")
        self.assertEqual(got["usage_kind"], "partial")
        self.assertIsNone(got["tokens_out"])

    def test_nothing_reported_is_none_and_absent(self):
        body = json.dumps({"choices": [{"text": "hi"}]}).encode()
        got = usage.extract(body, "application/json")
        self.assertEqual(got["usage_kind"], "absent")
        self.assertIsNone(got["tokens_in"])

    def test_streamed_counters_come_from_the_last_chunk(self):
        lines = [
            'data: {"choices":[{"delta":{"content":"a"}}]}',
            'data: {"choices":[{"delta":{"content":"b"}}]}',
            'data: {"done":true,"prompt_eval_count":30,"eval_count":12}',
            "data: [DONE]",
        ]
        body = ("\n\n".join(lines)).encode()
        got = usage.extract(body, "text/event-stream", streamed=True)
        self.assertEqual((got["tokens_in"], got["tokens_out"]), (30, 12))
        self.assertEqual(got["usage_kind"], usage.MEASURED)


    def test_ollama_ndjson_stream_is_usage_too(self):
        lines = [
            '{"message":{"content":"a"},"done":false}',
            '{"message":{"content":"b"},"done":false}',
            '{"done":true,"prompt_eval_count":21,"eval_count":7}',
        ]
        body = ("\n".join(lines) + "\n").encode()
        got = usage.extract(body, "application/x-ndjson", streamed=True)
        self.assertEqual((got["tokens_in"], got["tokens_out"]), (21, 7))
        self.assertEqual(got["usage_kind"], usage.MEASURED)


class Prices(unittest.TestCase):
    def test_local_model_costs_a_measured_zero(self):
        usd, kind = prices.cost("qwen3.5:9b-64k", 1000, 500)
        self.assertEqual(usd, 0.0)
        self.assertEqual(kind, "measured")

    def test_hosted_price_is_an_estimate(self):
        usd, kind = prices.cost("gpt-4o-mini", 1000000, 0)
        self.assertAlmostEqual(usd, 0.15)
        self.assertEqual(kind, "estimated")

    def test_provider_prefix_still_prices(self):
        usd, kind = prices.cost("openai/gpt-4o-mini", 1000000, 1000000)
        self.assertAlmostEqual(usd, 0.75)
        self.assertEqual(kind, "estimated")

    def test_unknown_model_is_unpriced_not_guessed(self):
        usd, kind = prices.cost("mystery-model:70b", 1000, 1000)
        self.assertIsNone(usd)
        self.assertEqual(kind, "unpriced")

    def test_no_tokens_means_no_cost(self):
        usd, kind = prices.cost("gpt-4o-mini", None, None)
        self.assertIsNone(usd)
        self.assertEqual(kind, "unmeasured")


if __name__ == "__main__":
    unittest.main()
