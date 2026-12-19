"""The local price table, and cost from it.

Cost is only computed from *measured* tokens. Prices carry their own kind:

* ``measured`` — a fact, not a guess: a locally served model has no per-token
  bill, so its cost is a measured zero.
* ``estimated`` — a published list price, which changes without asking us.

A model that is not in the table is ``unpriced``: cost is None and the report
counts it. Nothing is interpolated.
"""

__all__ = ["PRICES", "price_for", "cost"]

# USD per 1,000,000 tokens: (input, output, kind)
PRICES = {
    # Local runtimes: serving is metered by the electricity bill, not per token.
    "qwen3.5:9b-64k": (0.0, 0.0, "measured"),
    "qwen3.8:27b-64k-iq4xs": (0.0, 0.0, "measured"),
    "qwen3.8:27b-abliterated-64k": (0.0, 0.0, "measured"),
    "llama3.2:3b": (0.0, 0.0, "measured"),
    "nomic-embed-text": (0.0, 0.0, "measured"),
    # Hosted list prices, 2026-12: an estimate by construction.
    "gpt-4o-mini": (0.15, 0.60, "estimated"),
    "gpt-4o": (2.50, 10.00, "estimated"),
    "deepseek-chat": (0.28, 0.42, "estimated"),
}


def _base(model):
    """Strip a provider prefix such as ``ollama/`` and a digest suffix."""
    if not model:
        return ""
    name = model.split("/")[-1]
    if "@" in name:
        name = name.split("@")[0]
    return name


def price_for(model):
    """Return ``(input_per_mtok, output_per_mtok, kind)`` or None."""
    if not model:
        return None
    if model in PRICES:
        return PRICES[model]
    base = _base(model)
    if base in PRICES:
        return PRICES[base]
    return None


def cost(model, tokens_in, tokens_out):
    """Return ``(usd, kind)``; ``(None, 'unpriced')`` when the model is unknown."""
    price = price_for(model)
    if price is None:
        return None, "unpriced"
    if tokens_in is None and tokens_out is None:
        return None, "unmeasured"
    rate_in, rate_out, kind = price
    total = (tokens_in or 0) * rate_in / 1000000.0 + (tokens_out or 0) * rate_out / 1000000.0
    return total, kind
