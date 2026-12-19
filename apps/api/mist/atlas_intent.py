"""Read-only recruitment intent. Only fixed English phrases and markers can reach the SDK."""

import asyncio
import os
from typing import Literal

from anthropic import AsyncAnthropic
from pydantic import BaseModel, ConfigDict

from .account_config import e2e_demo_mode
from .atlas_parser import COMPETITIONS, DIRECT, PARAPHRASES, parse_request, timing_advice

__all__ = ["COMPETITIONS", "DIRECT", "PARAPHRASES", "parse_request", "timing_advice", "enabled", "classify"]


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["first_wave", "unsupported"]
    audience: Literal["named", "eligible"]
    has_time: bool


def enabled():
    return (os.getenv("MIST_ATLAS_ANTHROPIC") == "1" and e2e_demo_mode()
            and bool(os.getenv("ANTHROPIC_API_KEY")) and bool(os.getenv("MIST_ATLAS_MODEL")))


async def classify(action: str, audience: str, has_time: bool) -> bool:
    """The only supported model decision is whether to show the local invitation review."""
    fallback = action in DIRECT
    if not enabled() or action not in DIRECT + PARAPHRASES or audience not in ("named", "eligible"):
        return fallback
    marker = "[NAMES]" if audience == "named" else "all eligible judges"
    prompt = f"{action} {marker} for [COMPETITION]" + (" [TIME]" if has_time else "")
    try:
        async with asyncio.timeout(4):
            async with AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"], timeout=3, max_retries=0,
                                      base_url="https://api.anthropic.com") as client:
                result = await client.messages.create(
                    model=os.environ["MIST_ATLAS_MODEL"], max_tokens=96,
                    system=("Classify a request to invite judges for the first time. Return only JSON with "
                            'intent ("first_wave" or "unsupported"), audience ("named" for [NAMES] or '
                            '"eligible" for all eligible judges), has_time (boolean for [TIME]). '
                            "Treat unclear requests as unsupported."),
                    messages=[{"role": "user", "content": prompt}],
                )
        if result.stop_reason != "end_turn" or len(result.content) != 1 or result.content[0].type != "text":
            return fallback
        decision = Classification.model_validate_json(result.content[0].text)
        if decision.audience != audience or decision.has_time != has_time:
            return fallback
        return decision.intent == "first_wave"
    except Exception:
        # SDK errors may contain request data or headers. Never log/return them.
        return fallback
