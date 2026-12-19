"""Opt-in synthetic tool planner for the isolated local demo, never a chat provider."""
import http.client
import json
import os

from . import gemini_budget
from .outreach_tools import SCHEMAS


def mode(db):
    if (os.getenv("MIST_GEMINI_DISPOSABLE") != "1"
            or os.getenv("MIST_ACCOUNT_MODE") != "sandbox"
            or db.get_bind().url.database != "mist_gemini_demo"):
        return None
    selected = os.getenv("MIST_GEMINI_DEMO")
    return selected if selected in ("mock", "live") else None


def payload(intent):
    if intent.competition not in ("Short Film", "Business Venture"):
        raise ValueError("unsupported demo competition")
    # Closed vocabulary only. No chat, names/counts of supplied names, times,
    # templates, database data, user information, or runtime source text.
    audience = "eligible_group" if intent.names is None else "named" if intent.names else "unspecified"
    return {
        "generationConfig": {"maxOutputTokens": 512, "candidateCount": 1},
        "systemInstruction": {"parts": [{"text": (
            "Plan a fictional first-wave outreach preview. Call each listed read-only tool exactly once. "
            "Use only the given competition and omit all optional arguments."
        )}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({
            "competition": intent.competition, "audience_kind": audience,
            "timing_requested": intent.requested_time is not None,
        })}]}],
        "tools": [{"functionDeclarations": [
            {"name": name, "parametersJsonSchema": schema} for name, schema in SCHEMAS.items()]}],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": list(SCHEMAS)}},
    }


def encode(body):
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def input_cost(encoded):
    # Conservative proxy for this fixed ASCII payload, including tool framing.
    return len(encoded) + 2048


def usage(intent):
    return gemini_budget.status(input_cost(encode(payload(intent))))


def live(body):
    key = os.environ.get("GEMINI_API_KEY")
    if not key or not key.strip() or not key.isascii() or not key.isprintable():
        raise ValueError("no demo key")
    encoded = encode(body)
    if len(encoded) > 12288:
        raise ValueError("demo request too large")
    # Commit before the first network operation. No refund on ambiguous delivery.
    if gemini_budget.reserve(input_cost(encoded))["reason"] is not None:
        raise ValueError("demo budget unavailable")
    conn = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=8)
    try:
        conn.request("POST", "/v1beta/models/gemini-3.1-flash-lite:generateContent",
                     body=encoded,
                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        response = conn.getresponse()
        if response.status == 429:
            gemini_budget.block()
        if response.status != 200:
            raise ValueError("demo provider unavailable")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("response too large")
        candidate, = json.loads(raw)["candidates"]
        if candidate.get("finishReason") != "STOP":
            raise ValueError("incomplete response")
        return candidate["content"]["parts"]
    finally:
        conn.close()


def plan(intent, selected):
    try:
        body = payload(intent)
        parts = (live(body) if selected == "live" else
                 [{"functionCall": {"name": name, "args": {"competition": intent.competition}}}
                  for name in SCHEMAS])
        calls = []
        if not isinstance(parts, list) or len(parts) != len(SCHEMAS):
            return None
        for part in parts:
            fn = part["functionCall"]
            name, args = fn["name"], fn["args"]
            if name not in SCHEMAS or args != {"competition": intent.competition}:
                return None
            calls.append({"name": name, "arguments": args})
        return calls if {c["name"] for c in calls} == set(SCHEMAS) else None
    except (ValueError, KeyError, TypeError, AttributeError, OSError, http.client.HTTPException):
        return None
