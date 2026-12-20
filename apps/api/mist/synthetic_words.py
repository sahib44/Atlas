"""Lexical boundary for the fictional demo. No roster, provider or intent lookups."""

import re

NAMES = {"candidate_a": "Sam Sample", "candidate_b": "Jo Sample", "candidate_c": "Rae Sample"}
_MASKS = {name.lower(): token for token, name in NAMES.items()}
_NAME = re.compile(r"\b(?:" + "|".join(map(re.escape, _MASKS)) + r")\b")
_WORDS = frozenset("""
a an the this that these those it them their our my me i i'm i'd we we're we'll you us they
for to with from in on of as at by up out into and or but if so then also about around
can could would should will do does did is are be have has been not don't dont
haven't hasn't yet never except excluding only just all any some everyone who
what which how when instead again already still currently current now please thanks
hey hi yo ok okay yep yup yeah yes no nah actually wait sorry fine works good sounds
cool great perfect sure right let's lets lemme wanna gonna gotta tryna trynna trying need want
go ahead use take keep pick choose select add remove replace swap change switch move
set make get put together start bring load pull show open review preview draft prep
prepare send sending sent schedule scheduled reschedule plan line reach touch contact
contacted uncontacted outreach invite invites invitation invitations email emails mail
first wave waves round follow reminder reminders template message messages campaign
short film business venture competition comp category group projects judge judges
candidate candidates nominee nominees nomination nominations approved eligible ones
time day date tomorrow tmrw tmr today tonight next monday tuesday wednesday thursday
friday saturday sunday morning afternoon evening night later earlier am pm et eastern
same proposed suggestion accept confirm back better rather like
pls plz alright maybe hows how's bout late early push bump shift
ready down give run grab new old one two three both either other than leave
whos who's confirmed roster slots spots openings capacity many templates invited emailed history list look tell there
suggested slot timing sendin outta startin
""".split())
_TOKEN = re.compile(
    r"candidate_[abc]|[ap]\.m\.?|[a-z]+(?:'[a-z]+)?|"
    r"(?:[01]?\d|2[0-3])(?::[0-5]\d)?(?:[ap]\.?m\.?)?|[,.?!&-]"
)


def sanitize(text: str) -> str | None:
    """Accept only a short turn composed entirely of known instruction tokens."""
    if not isinstance(text, str) or not 1 <= len(text) <= 240:
        return None
    text = text.replace("’", "'")
    if not re.fullmatch(r"[A-Za-z0-9 ,.!?&':-]+", text):
        return None  # Includes literal candidate aliases, URLs, controls and non-ASCII lookalikes.
    text = _NAME.sub(lambda match: _MASKS[match[0]], " ".join(text.lower().split()))
    # Dots may separate sentences or appear in a.m./p.m., never form a hostname.
    if re.search(r"[a-z0-9]\.[a-z0-9]", re.sub(r"[ap]\.m\b", "am", text)):
        return None
    if re.search(r"\d[ ,.-]+\d", text):
        return None
    words = clocks = punctuation = 0
    end = 0
    for match in _TOKEN.finditer(text):
        token = match[0]
        if text[end:match.start()].strip():
            return None
        if token[0].isalnum():
            if match.start() and text[match.start() - 1].isalnum():
                return None
            if token[0].isdigit():
                clocks += 1
            elif token not in _WORDS and token not in NAMES and token not in ("a.m", "p.m", "a.m.", "p.m."):
                return None
            words += 1
        else:
            punctuation += 1
        end = match.end()
    if end != len(text) or not 1 <= words <= 40 or clocks > 2 or punctuation > 10:
        return None
    return text
