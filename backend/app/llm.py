"""The only place that calls Claude. Routes small/large, enforces the per-request budget, records cost."""

import logging
import os
import time

# Our own generation span records tokens and cost; the SDK's OpenTelemetry span would count every call twice.
os.environ.setdefault("ANTHROPIC_OPEN_TELEMETRY", "false")

import anthropic  # noqa: E402
import base64  # noqa: E402
from typing import TypeVar

from pydantic import BaseModel

from app import tracing
from app.config import config
from app.context import Ctx, short

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        m = config()["models"]
        _client = anthropic.Anthropic(timeout=m["timeout_s"], max_retries=m["max_retries"])
    return _client


def cost_inr(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = config()["pricing_usd_per_mtok"][model]
    usd = (input_tokens * price_in + output_tokens * price_out) / 1_000_000
    return usd * config()["usd_to_inr"]


def parse(ctx: Ctx, *, name: str, role: str, why: str, system: str, user: str,
                        output: type[T], max_tokens: int = 1024, image: tuple[str, bytes] | None = None) -> T | None:
    """Structured call. Returns None (caller falls back to code) on budget breach, API error or refusal.
    `image` is (media type, bytes). It goes to the model only: traces and tool records keep the text alone."""
    model = config()["models"][role]
    if ctx.cost_inr >= config()["budgets"]["max_cost_inr"]:
        ctx.fallbacks.append(f"{name}: budget_exceeded")
        return None
    t0 = time.perf_counter()
    with ctx.tool("llm", name, model=model, why=why, prompt=short(user, 600)) as rec, \
            tracing.span(name, as_type="generation", model=model, input={"system": system, "user": user, "image": bool(image)},
                         metadata={"why": why}) as gen:
        try:
            # Extraction needs no reasoning: Haiku runs with thinking off (about 1 s); Opus 5.5 cannot turn
            # thinking off, so it runs adaptive at low effort.
            thinking = {"type": "disabled"} if model.startswith("claude-haiku") else {"type": "adaptive"}
            resp = client().messages.parse(
                model=model, max_tokens=max_tokens, thinking=thinking, output_config={"effort": "low"},
                system=system, messages=[{"role": "user", "content": _content(user, image)}], output_format=output,
            )
        except anthropic.APIError as e:
            log.warning("%s failed: %s", name, e)
            ctx.fallbacks.append(f"{name}: api_error {type(e).__name__}")
            gen.update(level="ERROR", status_message=str(e))
            rec.update(status="fail", error=short(f"{type(e).__name__}: {e}", 200))
            return None
        ms = int((time.perf_counter() - t0) * 1000)
        u = resp.usage
        inr = cost_inr(model, u.input_tokens, u.output_tokens)
        ctx.cost_inr += inr
        ctx.model_calls.append({"name": name, "model": model, "why": why, "input_tokens": u.input_tokens,
                                "output_tokens": u.output_tokens, "cost_inr": round(inr, 5), "ms": ms})
        rec.update(input_tokens=u.input_tokens, output_tokens=u.output_tokens, cost_inr=round(inr, 5),
                   output=short(resp.parsed_output.model_dump(mode="json") if resp.parsed_output else None, 600))
        price_usd = inr / config()["usd_to_inr"]
        gen.update(output=resp.parsed_output.model_dump(mode="json") if resp.parsed_output else None,
                   usage_details={"input": u.input_tokens, "output": u.output_tokens},
                   cost_details={"total": price_usd}, metadata={"ms": ms, "cost_inr": inr})
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            ctx.fallbacks.append(f"{name}: {resp.stop_reason}")
            return None
        return resp.parsed_output


def _content(user: str, image: tuple[str, bytes] | None) -> str | list[dict]:
    if image is None:
        return user
    media_type, data = image
    return [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(data).decode()}},
            {"type": "text", "text": user}]
