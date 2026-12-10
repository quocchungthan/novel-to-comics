"""LiteLLM proxy callback: one spool line per model call, written to $TRACK_SPOOL.

It holds no tracker token and makes no network call; the finish step uploads the spool.
The slot name the CLI sends (opus-slot ...) is mapped to a canonical price-table name through
$TRACK_MODEL_MAP, so the secret Foundry deployment names never leave the runner. An unmapped slot
is recorded under its slot name (never the deployment name) and shows up as unpriced on the dashboard."""
import json, os, uuid
from datetime import datetime, timezone
try:
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:   # unit tests run without LiteLLM installed
    CustomLogger = object

DEFAULT_MAP = {"opus-slot": "gpt-6.2-astra", "sonnet-slot": "gpt-6.2-sol", "haiku-slot": "gpt-5.4-mini"}


def _g(o, k):
    return o.get(k) if isinstance(o, dict) else getattr(o, k, None)


def _model_map():
    try:
        m = json.loads(os.environ.get("TRACK_MODEL_MAP") or "")
        if isinstance(m, dict): return m
    except ValueError:
        pass
    return DEFAULT_MAP


def build_event(kwargs, response, start, end, ok, run_id, model_map):
    # kwargs["model"] is the real (secret) deployment name: never record it. The slot the client asked for is the model group.
    meta = (kwargs.get("litellm_params") or {}).get("metadata") or {}
    slot = str(meta.get("model_group") or "unknown-slot")[:100]
    ev = {"type": "call", "id": str(uuid.uuid4()), "run_id": run_id, "provider": "foundry",
          "model": str(model_map.get(slot, slot))[:100], "step": "llm", "purpose": slot,
          "status": "ok" if ok else "error", "attempt": 1,
          "latency_ms": max(0, int((end - start).total_seconds() * 1000)),
          "ts": datetime.now(timezone.utc).isoformat()}
    usage = _g(response, "usage") if ok and response is not None else None
    if usage:
        prompt = _g(usage, "prompt_tokens") or 0
        det = _g(usage, "prompt_tokens_details")
        cached = (_g(det, "cached_tokens") if det else None) or 0
        ev["input_tokens"] = max(0, prompt - cached)      # OpenAI counts cached tokens inside the prompt total
        ev["output_tokens"] = _g(usage, "completion_tokens") or 0
        if cached: ev["cache_read_tokens"] = cached
    cost = kwargs.get("response_cost")
    if isinstance(cost, (int, float)) and cost > 0: ev["gateway_cost_usd"] = float(cost)   # 0 means LiteLLM has no price for the deployment name
    return ev


class TrackCallback(CustomLogger):
    def _write(self, kwargs, response, start, end, ok):
        spool, run_id = os.environ.get("TRACK_SPOOL"), os.environ.get("TRACK_RUN_ID")
        if not (spool and run_id): return
        try:
            ev = build_event(kwargs, response, start, end, ok, run_id, _model_map())
            with open(spool, "a") as f: f.write(json.dumps(ev) + "\n")
        except Exception:
            pass   # tracking must never break a model call

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        self._write(kwargs, response_obj, start_time, end_time, True)

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        self._write(kwargs, None, start_time, end_time, False)


proxy_handler_instance = TrackCallback()
