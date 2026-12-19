"""Token accounting — measured, partial, or absent. Never estimated.

The proxy is a transparent observer: it reads the body the endpoint already
sent and takes the usage fields the endpoint already reported. If an endpoint
reports none, the ledger says so (``absent``) and estimates nothing.
"""

import json

__all__ = ["extract", "MEASURED", "PARTIAL", "ABSENT"]

MEASURED = "measured"
PARTIAL = "partial"
ABSENT = "absent"


def _pair_from_object(obj):
    """Pull (input, output) tokens out of one decoded JSON object, if it has them."""
    if not isinstance(obj, dict):
        return None, None

    usage = obj.get("usage")
    if isinstance(usage, dict):
        tin = usage.get("prompt_tokens", usage.get("input_tokens"))
        tout = usage.get("completion_tokens", usage.get("output_tokens"))
        if tin is not None or tout is not None:
            return tin, tout

    # Ollama shape, both on /api/chat and /api/generate.
    if "prompt_eval_count" in obj or "eval_count" in obj:
        return obj.get("prompt_eval_count"), obj.get("eval_count")

    return None, None


def _int_or_none(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _model_from_object(obj):
    if isinstance(obj, dict) and isinstance(obj.get("model"), str):
        return obj["model"]
    return None


def extract(body, content_type="", streamed=False):
    """Return ``{"tokens_in", "tokens_out", "usage_kind", "model"}`` for a body.

    ``body`` is the raw response payload (bytes). A streamed SSE body is scanned
    line by line and the last usage-bearing event wins, because that is where
    OpenAI and Ollama both put it.
    """
    result = {"tokens_in": None, "tokens_out": None, "usage_kind": ABSENT, "model": None}
    if not body:
        return result

    text = body.decode("utf-8", "replace")
    is_sse = "text/event-stream" in (content_type or "").lower() or streamed

    obj = None
    if not is_sse:
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None

    if is_sse or obj is None:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            # SSE frames are "data: {...}"; Ollama's native stream is NDJSON.
            payload = line[5:].strip() if line.startswith("data:") else line
            if not payload or payload == "[DONE]":
                continue
            try:
                event = json.loads(payload)
            except ValueError:
                continue
            tin, tout = _pair_from_object(event)
            model = _model_from_object(event)
            if model and not result["model"]:
                result["model"] = model
            if tin is not None or tout is not None:
                result["tokens_in"] = _int_or_none(tin)
                result["tokens_out"] = _int_or_none(tout)
        if result["tokens_in"] is not None or result["tokens_out"] is not None:
            if result["tokens_in"] is not None and result["tokens_out"] is not None:
                result["usage_kind"] = MEASURED
            else:
                result["usage_kind"] = PARTIAL
        return result

    result["model"] = _model_from_object(obj)
    tin, tout = _pair_from_object(obj)
    result["tokens_in"] = _int_or_none(tin)
    result["tokens_out"] = _int_or_none(tout)
    if result["tokens_in"] is not None and result["tokens_out"] is not None:
        result["usage_kind"] = MEASURED
    elif result["tokens_in"] is not None or result["tokens_out"] is not None:
        result["usage_kind"] = PARTIAL
    return result
