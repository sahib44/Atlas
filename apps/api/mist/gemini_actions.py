"""Opt-in structured extraction for the disposable fictional demo only."""
import http.client
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from . import atlas_gemini_demo as demo
from .atlas_parser import Invitation
from .gemini_conversation_mock import apply_patch


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["first_wave", "change_time", "confirm_proposed_time",
                    "change_competition", "approved_group", "clarify"]
    value: Literal["", "Short Film", "Business Venture", "10 tomorrow", "9 pm", "3pm", "3 pm"] = ""


# Local lookup only. Each row supplies an independent synthetic utterance and
# the only permitted effect. Never interpolate the lookup key or session state.
CASES = {
    "let's send some short film first waves": ("Prepare initial invitations for Short Film.", "first_wave", "Short Film"),
    "current approved nominations": ("Use the presently approved nominees.", "approved_group", ""),
    "actually make it 10 tomorrow": ("Move the draft to 10 tomorrow.", "change_time", "10 tomorrow"),
    "can we schedule that for 9 pm?": ("Could we use 9 pm instead?", "change_time", "9 pm"),
    "8 am is fine": ("I accept the proposed morning time.", "confirm_proposed_time", ""),
    "yes, 8 am works": ("Agreed, use the suggested morning slot.", "confirm_proposed_time", ""),
    "switch to business venture": ("Change the competition to Business Venture.", "change_competition", "Business Venture"),
    "switch to short film": ("Use Short Film as the competition instead.", "change_competition", "Short Film"),
    "schedule for 3pm": ("Set the preview time to 3pm.", "change_time", "3pm"),
    "make it 3 pm instead": ("Change the requested hour to 3 pm.", "change_time", "3 pm"),
    "make it 3pm or 4pm": ("I'm considering either 3pm or 4pm.", "clarify", ""),
    "don't schedule for 9 pm": ("Do not use the evening time.", "clarify", ""),
}


def payload(prompt):
    return {
        "systemInstruction": {"parts": [{"text": (
            "Classify one fictional invitation preview edit. For first_wave or change_competition "
            "copy the competition into value. For change_time copy only the literal time and day. "
            'For a request to use approved nominees return {"action":"approved_group","value":""}. '
            'For acceptance of the proposed time return {"action":"confirm_proposed_time","value":""}. '
            'For negation or alternatives return {"action":"clarify","value":""}. '
            'These three actions take no argument. Never copy an audience or proposed time into value.'
        )}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": Action.model_json_schema(),
                             "maxOutputTokens": 256, "candidateCount": 1, "temperature": 0},
    }


def interpret(question, context, mode):
    case = CASES.get(" ".join(question.casefold().replace("’", "'").split()))
    if not case or (not context and case[1] != "first_wave"):
        return None, {}
    prompt, allowed, literal = case
    body = payload(prompt)
    result = None
    try:
        if mode == "live":
            part, = demo.live(body)
            raw = part["text"]
        else:
            raw = json.dumps({"action": allowed, "value": literal})
        edit = Action.model_validate_json(raw)
        if (edit.action, edit.value) == (allowed, literal):
            if edit.action in ("first_wave", "change_competition"):
                result = Invitation(edit.value, [], None, "preview", edit.action == "change_competition")
            elif edit.action == "approved_group":
                result = Invitation(context, None, None, "reply", True)
            elif edit.action == "change_time":
                result = apply_patch({"action": "time", "time": edit.value}, question, context)
            elif edit.action == "confirm_proposed_time":
                result = {"accept_proposal": True}
            else:
                result = {"clarify_only": True}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, http.client.HTTPException):
        pass  # One attempt only. The caller retains the local preview path.
    return result, {"outreach_planner": mode if result else "fallback",
                    "gemini_usage": demo.gemini_budget.status(demo.input_cost(demo.encode(body)))}
