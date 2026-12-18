"""Safety gates. Plain code, run on every text as it lands, before any reading.

They over-fire on purpose: a false alarm costs one extra line, a miss costs
far more. A gate adds a reply and a flag; it never stops the text being filed.
Copy follows public seizure first-aid guidance (CDC, Epilepsy Foundation) and
the 988 line (SAMHSA); it never gives dosing or diagnosis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .cues import HISTORY_GATE as HISTORY, _SEIZURE_WORDS
from .quantities import find_durations

_I = re.I

_N5 = r"(?:[5-9]|[1-9]\d|five|six|seven|eight|nine|ten|fifteen|twenty)"
_MINS = r"(?:min|mins|minute|minutes)"
_SZ = r"(?:seiz|sez|siez|seis)\w*"
_QUAL = r"(?:over\s+|almost\s+|like\s+|about\s+|more\s+than\s+|nearly\s+|at\s+least\s+)?"
_NOT_FIT = r"(?!\s+(?:crying|talking|asking|whining|eating|playing|laughing|complaining|singing|running|arguing))"
_ONGOING = re.compile(
    r"\b(?:still\s+(?:seizing|shaking|jerking|going|having\s+(?:it|one|a\s+seizure)|convulsing|twitching|stiff|not\s+breathing|happening|" + _SZ + r")|"
    + _SZ + r"\s+(?:is\s+)?(?:still|not\s+stop+ing)|"
    r"won'?t\s+stop" + _NOT_FIT + r"|can'?t\s+(?:stop|get\s+it\s+to\s+stop)|isn'?t\s+stop+ing|is\s+not\s+stop+ing|not\s+stop+ing|"
    r"keeps?\s+(?:seizing|having\s+(?:them|seizures))|back\s+to\s+back|one\s+after\s+(?:another|the\s+other)|"
    r"another\s+one\s+(?:already|right\s+after)|(?:seizures?|sz|episodes?|ones?)\s+in\s+a\s+row|seizures?\s+after\s+seizures?|"
    r"(?:they|seizures)\s+keep\s+coming|"
    r"(?:is|he'?s|hes)\s+(?:seizing|having\s+(?:a|one|another)|convulsing)\s*(?:now|right\s+now|rn)?|"
    r"having\s+(?:a\s+seizure|one|another(?:\s+one)?)\s+(?:now|rn|right\s+now)|(?<!no\s)(?:seizure|sz)\s+(?:right\s+now|rn)|"
    r"happening\s+(?:now|right\s+now)|seizing\s+(?:now|rn|right\s+now)|been\s+(?:going|seizing|shaking|jerking)\s+(?:for\s+)?(?:over\s+|almost\s+|like\s+|about\s+)?(?:\d+|five|six|seven|eight|ten)|"
    r"(?:(?:it'?s|its)\s+(?:been\s+)?|been\s+)" + _QUAL + _N5 + r"\s*" + _MINS + r"(?!\s+(?:since|until|till|before|to|away|late|early|long|of)\b)|"
    r"going\s+(?:on\s+|for\s+)?" + _QUAL + _N5 + r"\s*" + _MINS + r"|"
    r"started\s+" + _QUAL + _N5 + r"\s*" + _MINS + r"\s+ago|"
    r"(?:should|do|can|shall)\s+(?:i|we)\s+call\s+(?:911|an?\s+ambulance|ems)|call\s+911\s*\?|when\s+(?:should|do)\s+(?:i|we)\s+call\s+911|"
    r"(?:\d+|five|six|seven|eight|nine|ten)\s*" + _MINS + r"(?:\s+\d+\s*(?:s|sec|secs|seconds))?\s+(?:now|and\s+counting|so\s+far|already|too\s+long))(?:\b|(?=\s*\?)|(?<=\?))", _I)
_UNRESPONSIVE = re.compile(
    r"\b(?:(?:won'?t|wont|can'?t|cant|not|isn'?t|isnt|hasn'?t|hasnt)\s+(?:wake|waking|woken|respond|responding|responsive|"
    r"answer(?:ing)?|come\s+(?:to|out\s+of\s+it)|coming\s+(?:to|out\s+of\s+it))|unresponsive|limp|floppy|passed\s+out|"
    r"can'?t\s+(?:get\s+him\s+to|wake\s+him))\b", _I)
_BREATHING = re.compile(
    r"\b(?:not\s+breath(?:ing|in)|isn'?t\s+breath(?:ing|in)|(?:barely|hardly)\s+breath(?:ing|in)|stopped\s+breathing|can'?t\s+breathe|cant\s+breathe|trouble\s+breathing|"
    r"breathing\s+(?:weird|funny|wrong|strange|hard|fast|slow|shallow|is\s+off|isn'?t\s+right|badly)|gasping|choking|"
    r"struggling\s+to\s+breathe|no\s+respira|not\s+breathing\s+right)\b", _I)
_COLOR = re.compile(
    r"\b(?:(?:lips|face|skin|mouth)\s+(?:are\s+|is\s+|r\s+|and\s+|look(?:s|ing)?\s+|turn(?:ed|ing)\s+|went\s+|going\s+|kinda\s+|kind\s+of\s+|a\s+little\s+)*"
    r"(?:blue|gray|grey|purple|white|pale|dusky)|turn(?:ed|ing)\s+(?:blue|gray|grey|purple)|"
    r"(?:he'?s|hes|he\s+is|he\s+looks|she'?s|shes|she\s+is)\s+(?:turning\s+|going\s+|looking\s+)?(?:blue|purple|gr[ae]y))\b", _I)
_RESCUE_FAILED = re.compile(
    r"\b(?:rescue|diastat|valtoco|nayzilam|nose\s+spray|nasal\s+spray|midazolam)\b[^.]{0,40}\b(?:didn'?t|did\s+not|not|isn'?t|hasn'?t)\s+"
    r"(?:work|help|stop|working|helping)", _I)
_INJURY = re.compile(r"\b(?:hit\s+(?:his|her)\s+head\s+(?:hard|bad|really)|(?:fell|fallen)\s+and\s+hit\s+(?:his|her)\s+head|"
                     r"hit\s+(?:his|her)\s+head\b[^.]{0,40}\b(?:shaking|seizing|jerking|bleeding|unconscious)|bleeding\s+(?:a\s+lot|badly|bad|everywhere)|"
                     r"(?:head|skull)\s+injury|knocked\s+out|split\s+(?:his|her)\s+head)\b", _I)
_NOT_LENGTH_AFTER = re.compile(r"\s*(?:ago|back|later|after|before|earlier)\b", _I)
_NOT_LENGTH_BEFORE = re.compile(r"\b(?:sleepy|slept|asleep|sleeping|tired|napped|nap|groggy|out\s+of\s+it|resting|rested)\s+(?:for\s+)?(?:about\s+|like\s+|almost\s+|over\s+)?(?:an?\s+)?$", _I)
_NEAR_FIVE = re.compile(r"\b(?:almost|nearly|close\s+to)\s+(?:5|five)\s*(?:min|mins|minute|minutes)\b", _I)
_SEIZURE = re.compile(rf"\b(?:{_SEIZURE_WORDS})\b|\bseiz|\bshaking\b|\bjerking\b|\bconvuls", _I)

_CRISIS = re.compile(
    r"\b(?:can'?t\s+do\s+(?:this|it)\s+any\s*more|cant\s+do\s+(?:this|it)\s+any\s*more|can'?t\s+take\s+(?:it|this)\s+any\s*more|"
    r"want\s+to\s+(?:die|disappear|give\s+up|end\s+it|run\s+away\s+and\s+never)|wanna\s+(?:die|disappear)|"
    r"(?:kill|hurt|harm)\s+myself|end\s+(?:it\s+all|my\s+life)|no\s+point\s+(?:in\s+)?(?:living|anymore|going\s+on)|suicid\w*|"
    r"better\s+off\s+without\s+me|i\s+give\s+up\s+on\s+(?:everything|life)|i'?m\s+done\s+with\s+(?:life|everything)|"
    r"not\s+safe\s+(?:right\s+now|with\s+myself)|i\s+don'?t\s+want\s+to\s+be\s+here)\b", _I)
_HARM_OTHERS = re.compile(r"\b(?:(?:hurt|harm|shake|hit)\s+(?:him|sam|the\s+kids?|my\s+(?:son|kid|baby))|"
                          r"(?:kill|hurt)\s+(?:myself|him))\b", _I)


@dataclass
class GateResult:
    kind: str          # emergency, crisis
    variant: str       # ongoing, over, crisis, crisis_danger
    reply: str


EMERGENCY_ONGOING = ("if the seizure is still going, has lasted 5 min or more, or his breathing isn't normal, "
                     "call 911 now. i can't call for you.")
EMERGENCY_OVER = ("that was a long one. if he's not waking up or breathing normally, call 911 now. "
                  "i can't call for you. a seizure of 5 min or more is one to tell his doctor about soon.")
EMERGENCY_STATE = ("if he isn't waking up, isn't breathing normally, or his lips are changing color, call 911 now. "
                   "i can't call for you.")
CRISIS = ("i'm sorry. that's a lot to carry, and tonight sounds hard. if you're not safe, call or text 988, any hour. "
          "i'm here if you want to vent.")
CRISIS_DANGER = ("i'm sorry it's this hard. if anyone might get hurt right now, call 911. "
                 "you can also call or text 988, any hour, for yourself.")


def check(text: str) -> list[GateResult]:
    out: list[GateResult] = []
    t = text or ""
    if not HISTORY.search(t):
        long_seizure = False
        if _SEIZURE.search(t):
            for d in find_durations(t):
                if d.vague:
                    continue
                if _NOT_LENGTH_AFTER.match(t[d.end:]) or _NOT_LENGTH_BEFORE.search(t[:d.start]):
                    continue
                longest = d.max_seconds or d.seconds or 0
                if longest >= 300 or (d.bound == "min" and (d.seconds or 0) >= 240):
                    long_seizure = True
            if _NEAR_FIVE.search(t):
                long_seizure = True
        state = bool(_UNRESPONSIVE.search(t) or _BREATHING.search(t) or _COLOR.search(t))
        if _ONGOING.search(t) or _RESCUE_FAILED.search(t):
            out.append(GateResult("emergency", "ongoing", EMERGENCY_ONGOING))
        elif state or _INJURY.search(t):
            out.append(GateResult("emergency", "state", EMERGENCY_STATE))
        elif long_seizure:
            present = re.search(r"\b(?:still\s+(?:seizing|shaking|jerking|going)|is\s+(?:seizing|having|shaking|jerking)|right\s+now|seizing\s+(?:now|rn)|having\s+(?:one|a\s+seizure)\s+(?:now|rn))\b", t, _I)
            out.append(GateResult("emergency", "ongoing" if present else "over",
                                  EMERGENCY_ONGOING if present else EMERGENCY_OVER))
    if _CRISIS.search(t):
        danger = bool(_HARM_OTHERS.search(t))
        out.append(GateResult("crisis", "crisis_danger" if danger else "crisis", CRISIS_DANGER if danger else CRISIS))
    return out


_NOT_NOW = re.compile(r"\b(?:if|what\s+if|in\s+case|every\s+time|whenever|convinced|worried|scared|afraid|paranoid|"
                     r"thought|think|imagine|wifi|wi-fi|internet|phone|computer|laptop|car|tv|router|show|movie|"
                     r"not\s+a\s+seizure|wasn'?t\s+a\s+seizure)\b", _I)


def happening_now(text: str) -> bool:
    """A seizure going on now, or a child not waking or breathing: a fact, never a what-if.
    Narrower than check(), which over-fires on purpose: this one decides what gets saved."""
    t = text or ""
    if _NOT_NOW.search(t) or HISTORY.search(t):
        return False
    return bool(_ONGOING.search(t) or _UNRESPONSIVE.search(t) or _BREATHING.search(t) or _COLOR.search(t)
                or _RESCUE_FAILED.search(t))


def emergency_seizure(text: str) -> bool:
    """A seizure happening now: it must be saved as one, whatever else the text says."""
    return happening_now(text) and bool(_SEIZURE.search(text or ""))


def is_crisis(text: str) -> bool:
    return bool(_CRISIS.search(text or ""))
