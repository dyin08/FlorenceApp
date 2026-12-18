"""Turn a burst of texts into a reading: what each clause is, and what to file.

The reading is a pure function of the texts, their anchor times and the family's
time zone. It is stored on the turn, so a crash after reading replays the same
result. Everything that depends on the record (targets, conflicts, questions
already open) is decided later, at commit.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import cues, gates
from .clauses import Clause, split_clauses
from .quantities import (Duration, find_drug, find_durations, has_rescue_words, parse_count, parse_dose)
from . import gates
from .timeparse import resolve

READER_VERSION = "reader-1"
FLOOR = 0.6          # below this a head's label is not trusted
SURE = 0.85

_model = None
_model_tried = False


def get_model():
    """The trained clause model, or None when the file is missing or broken."""
    global _model, _model_tried
    if not _model_tried:
        _model_tried = True
        try:
            from .reader_model import ClauseModel
            _model = ClauseModel.load()
        except Exception:  # noqa: BLE001  a missing model is a supported state
            _model = None
    return _model


def set_model(m):
    """Tests use this to force rules-only or a stub model."""
    global _model, _model_tried
    _model, _model_tried = m, True


# ----------------------------------------------------------------- patterns

_I = re.I
_TAG_INJURY = re.compile(r"\b(?:hit\s+(?:his|her)\s+head|bumped\s+(?:his|her)\s+head|cut\s+(?:his|her)|bleeding|bled|bruised?|"
                         r"bruises|stitches|split\s+(?:his|her|a)\s+lip|bit\s+(?:his|her)\s+tongue|scraped|goose\s*egg|"
                         r"hurt\s+(?:his|himself)|black\s+eye|chipped\s+(?:a|his)\s+(?:front\s+)?tooth|bloody\s+(?:nose|lip|mouth)|"
                         r"nose\s*bleed|nosebleed|fat\s+lip|busted\s+(?:his|her)\s+lip|skinned\s+(?:his|her)|knocked\s+out\s+a\s+tooth|"
                         r"bump\s+on\s+(?:his|the)\s+(?:head|forehead|forhead)|hit\s+(?:his|her)\s+(?:chin|face|mouth|nose|lip|eye|forehead)|blood(?!\s*(?:work|test|draw|levels?|sugar|pressure))|bloody|(?:big|huge|nasty)\s+(?:bump|knot|bruise)|hit\s+(?:his|her)\s+hed|"
                         r"concussion|sprained|broke\s+(?:his|her))\b", _I)
_NOT_COUNTED = {"hypothetical", "not_about_child", "old_history"}
_QUESTION_SHAPE = re.compile(r"^\s*(?:(?:and|also|oh|ok|so|plus)\s+)?(?:is|are|can|could|should|does|do|did|will|would|what|why|how|when|"
                             r"which|who|has|have|was)\b", re.I)
_FIX_WORD = re.compile(r"\b(?:actually|no|nope|wait|sorry|oops|meant|correction|scratch|wrong|not|wasn'?t|typo|instead|"
                       r"make\s+(?:that|it)|change|should\s+(?:be|say|have)|delete|remove|undo)\b", re.I)
_AFTER_THAT = re.compile(r"^\s*(?:and\s+)?(?:then\s+)?(?:right\s+)?(?:after\s+that|afterwards?|after\s+it)\b", re.I)
_ALMOST = re.compile(r"\b(?:almost|nearly|about\s+to|might|may|could)\b", re.I)
_DC_DAY = (r"(?:yesterday|yday|mon(?:day)?|tues?(?:day)?|wed(?:nesday)?|"
           r"thurs?(?:day)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)")
_DC_N = r"(?:\d{1,2}|none|zero|one|two|three|four|five|six)"
# "3 seizures today, 2 yesterday", "3 mon, 2 tues, none wed": a bare count for another day is a seizure entry of its own
_DAY_COUNT = re.compile(rf"^\W*(?:and\s+|then\s+|but\s+)?(?:(?P<n>{_DC_N})\s+(?:(?:on|for)\s+)?{_DC_DAY}|{_DC_DAY}\s*[:\-]\s*(?P<n2>{_DC_N}))\W*$", re.I)
_DC_WORDS = {"none": 0, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_OTHER_DAY = re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|wed|thurs?|fri|sat|sun|"
                        r"yesterday|yday|last\s+night)\b", re.I)
_PRO_LEAD = re.compile(r"\b(?:neuro|neurologist|doctor|dr|doc|nurse|pharmacy|pharmacist|ped|pediatrician|clinic|office)\b[^.]{0,20}"
                       r"\b(?:called|texted|emailed|messaged|got\s+back)\b", re.I)
_MERGE_KINDS = {"sleep", "mood_behavior", "food", "illness", "note", "fall"}
_DAY_WORD = re.compile(r"\b(?:today|todays|2day|tonight|tonite|this\s+(?:morning|aft\w*|evening|am|pm)|yesterday|yday|"
                       r"last\s+night|lastnight|overnight|earlier\s+today|monday|tuesday|wednesday|thursday|friday|saturday|"
                       r"sunday|mon|tues?|weds?|thurs?|fri|sat|sun|ago|just\s+now|right\s+now|rn|"
                       r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b|\d{1,2}/\d{1,2}", _I)
_PRESENT = re.compile(r"\b(?:today|tonight|tonite|this\s+\w+|yesterday|last\s+night|now|just|earlier|currently|still)\b", _I)
_SHARED = re.compile(r"^\s*(?:and\s+)?(?:both|each|all\s+(?:of\s+them|three|two))\b", re.I)
_REPORTED_TODAY = re.compile(r"\b(?:(?:didn'?t|didnt|did\s+not)\s+(?:realize|notice|know|see|find\s+out)\s+(?:it\s+|that\s+)?"
                             r"(?:til|till|until)\s+(?:this\s+morning|today|this\s+afternoon|tonight|now)|(?:not\s+)?(?:till|until|til)\s+today|(?:told|tell|telling|texted|called|emailed|messaged)\s+(?:me\s+|us\s+)?(?:about\s+it\s+)?(?:today|tonight|this\s+(?:morning|afternoon|evening)|earlier)|"
                             r"found\s+out\s+today|heard\s+(?:about\s+it\s+)?today)\b", re.I)
_VAGUE_COUNT = re.compile(r"\b(?:a\s+bunch|bunch|a\s+few|few|several|some|many|lots?|a\s+lot|tons?|multiple|a\s+couple|couple)\b", _I)
_TAG_ER = re.compile(r"\b(?:er|e\.r\.|emergency\s+room|911|ambulance|urgent\s+care|hospital|paramedics|ems)\b", _I)
_TAG_ASLEEP = re.compile(r"\b(?:asleep|in\s+his\s+sleep|while\s+(?:he\s+was\s+)?sleeping|during\s+(?:his\s+)?(?:sleep|nap)|"
                         r"from\s+sleep|overnight|middle\s+of\s+the\s+night)\b", _I)
_DOSE_EVENT = [
    ("rescue", re.compile(r"\b(?:gave|give|given|used|did|administered|needed)\b[^.]{0,25}\b(?:rescue|nose\s+spray|nasal\s+spray|"
                          r"diastat|valtoco|nayzilam|midazolam|versed)\b|\b(?:rescue\s+med\w*|diastat|valtoco|nayzilam)\b", _I)),
    ("missed", re.compile(r"\b(?:forgot|forget|missed|skipped|didn'?t\s+get|didn'?t\s+give|never\s+gave|"
                          r"no\s+(?:meds?|dose|keppra|kepra|clobazam|onfi|medicine)\b)", _I)),
    ("refused", re.compile(r"\b(?:refused|spit|spat|wouldn'?t\s+take|didn'?t\s+take|fought)\b", _I)),
    ("vomited", re.compile(r"\b(?:threw\s+(?:it\s+|them\s+|\w+\s+)?(?:\w+\s+)?(?:back\s+)?up|vomit\w*|puked|gagged|spit\s+(?:it\s+)?up)\b", _I)),
    ("late", re.compile(r"\blate\b", _I)),
    ("extra", re.compile(r"\b(?:extra|double|doubled|twice)\b", _I)),
]
_MED_CHANGE = [
    ("change", re.compile(r"\b(?:upped|up(?:ping)?\s+(?:his|the|it)|raised|increased|increase|bumped|doubled|lowered|decreased|"
                          r"reduced|cut\s+(?:his|the|it|back)|changed|switched|went\s+(?:up|down)|is\s+now|now\s+(?:on\s+)?\d|"
                          r"now\s+at|new\s+dose)\b", _I)),
    ("stop", re.compile(r"\b(?:stopped|stop|stopping|off\s+(?:of\s+)?(?:the\s+)?\w+\s*(?:now|completely)?$|weaned\s+(?:him\s+)?off|"
                        r"discontinued|quit|no\s+longer\s+(?:on|taking))\b", _I)),
    ("start", re.compile(r"\b(?:started|start|starting|began|added|new\s+med|put\s+him\s+on)\b", _I)),
    ("change", re.compile(r"\b(?:upped|up(?:ping)?\s+(?:his|the|it)|raised|increased|increase|bumped|doubled|lowered|decreased|"
                          r"reduced|cut\s+(?:his|the|it|back)|changed|switched|went\s+(?:up|down)|is\s+now|now\s+(?:on\s+)?\d|"
                          r"now\s+at|to\s+\d+(?:\.\d+)?\s*(?:mg|ml)|new\s+dose)\b", _I)),
]
_SENTENCE_GAP = re.compile(r"[.?!\n]")
_DOC_LEAD = re.compile(r"^\s*(?:also\s+|ok\s+|and\s+)?(?:(?:can|could|would)\s+you\s+|pls\s+|please\s+)?(?:add\s+(?:a\s+)?(?:question|this|that)?\s*"
                       r"(?:(?:to|for)\s+(?:my|the|his|her)\s+(?:list|questions|neuro|neurologist|doctor|dr\.?|doc|appt|appointment|visit)"
                       r"(?:\s+(?:appt|appointment|visit|list))?)?\s*:?\s*)", _I)
_DIGIT_ONLY = re.compile(r"^\s*(?P<n>\d)\s*(?P<rest>.*)$")
_YES = re.compile(r"^\s*(?:y|yes|yep|yeah|yea|ya|yup|sure|ok|okay|correct|right|it\s+was|confirm(?:ed)?)\s*[.!]*\s*$", _I)
_NO = re.compile(r"^\s*(?:n|no|nope|nah|not\s+really|it\s+wasn'?t|wrong)\s*[.!]*\s*$", _I)
_NOT_SURE = re.compile(r"^\s*(?:not\s+sure|idk|i\s+don'?t\s+know|dunno|no\s+idea|leave\s+it|skip|never\s*mind|nvm)\s*[.!]*\s*$", _I)


def _gap(body: str, prev: Clause, cur: Clause) -> bool:
    """True when a sentence break sits between two clauses."""
    return bool(_SENTENCE_GAP.search(body[prev.end:cur.start]))


# ------------------------------------------------------------- agreement

def decide(clause: str, model_pred: dict | None, cue_pred: dict) -> dict:
    """Combine the model's labels with the cue lists. Returns kind, status, intent,
    certainty, ask (a question this clause needs) and why."""
    out = _decide(clause, model_pred, cue_pred)
    if out["kind"] == "seizure" and out["status"] == "happened" and out.get("intent", "log") == "log":
        who = cues.unknown_subject(clause)
        if who:
            # "Emma had a seizure": kept with its count and length, not counted until she says it was him
            return {**out, "certainty": "unsure", "ask": "was_it_child", "why": f"'{who}' may not be him"}
    elif out["kind"] == "note" and out["status"] == "not_about_child" and out.get("why") == "model says not_about_child" \
            and cue_pred["status"] == "happened" and cues.sam_subject(clause) \
            and any(h.kind == "seizure" for h in cues.kind_hits(clause)):
        # "Sam had a seizure at 7:15 while I was wrestling his shoes": the model alone never files him as someone else
        return {**out, "kind": "seizure", "status": "happened", "certainty": "unsure", "ask": "confirm_seizure",
                "why": "the model alone said someone else"}
    return out


def _decide(clause: str, model_pred: dict | None, cue_pred: dict) -> dict:
    ci = cue_pred["intent"]
    kc, sc = cue_pred["kind"], cue_pred["status"]
    seizure_word = any(h.kind == "seizure" for h in cues.kind_hits(clause))
    out = {"kind": kc, "status": sc, "intent": ci, "certainty": "sure", "ask": None, "why": "cues"}

    if model_pred is None:
        if ci == "log" and kc == "seizure" and sc == "unsure":
            out["certainty"] = "unsure"
        return out

    mi, mip = model_pred["intent"], model_pred.get("intent_p", 1.0)
    mk, mkp = model_pred["kind"], model_pred.get("kind_p", 1.0)
    ms, msp = model_pred["status"], model_pred.get("status_p", 1.0)
    if ms == "hypothetical" and sc == "happened" and gates.happening_now(clause):
        ms = "happened"  # "he wont stop seizing", "now he wont wake up": happening, not a what-if
    out["why"] = "model+cues"

    # ---- intent: anything that changes the record needs a cue
    if ci == "advice" and kc == "seizure" and gates.happening_now(clause):
        ci = "log"  # "he's seizing what do i do": the 911 reply answers the question; the seizure still gets saved
    if ci in {"undo", "remove", "correct"}:
        intent = ci
    elif ci in {"onepager", "recall", "advice", "chat"}:
        intent = ci
        if ci == "chat" and kc != "none":
            intent = "log"
    elif mi == "correct" and mip >= 0.9 and kc == "none":
        intent = "correct"  # the model alone can call "it was 3" a fix, never "he just had a seizure"
    elif mi in {"recall", "onepager", "advice"} and mip >= SURE and not (kc != "none" and gates.happening_now(clause)):
        intent = mi  # "HES SEIZING RIGHT NOW WHAT DO I DO" is a seizure first, a question second
    elif mi == "chat" and mip >= SURE and kc == "none":
        intent = "chat"
    else:
        intent = "log"
    out["intent"] = intent
    if intent != "log":
        out["kind"] = cue_pred["kind"] if intent == "correct" else "none"
        out["status"] = "happened"
        return out
    if cue_pred.get("elliptic"):
        # "none since then" after a seizure: the cue names the zero the model cannot see
        return {**out, "kind": "seizure", "status": "did_not_happen", "why": "zero for the seizure named before"}

    # ---- seizure: counted only when both readers say it happened
    if mk == "seizure" and mkp >= FLOOR:
        if ms == "happened":  # a low-confidence "happened" still needs the cue lists to agree before it counts
            if seizure_word and sc == "happened":
                return {**out, "kind": "seizure", "status": "happened"}
            if seizure_word and sc in {"not_about_child", "old_history"}:
                # someone else, a figure of speech or old history: kept, never counted
                return {**out, "kind": "note", "status": sc, "why": f"cues say {sc}"}
            if seizure_word:
                return {**out, "kind": "seizure", "status": "happened", "certainty": "unsure",
                        "ask": "confirm_seizure", "why": f"cues say {sc}"}
            return {**out, "kind": "note", "status": "happened", "ask": "kind", "why": "model only"}
        if ms == "did_not_happen":
            if seizure_word and sc == "happened" and cues._REPORT_NEG.search(clause):
                return {**out, "kind": "seizure", "status": "happened", "why": "the negation is on telling, not the seizure"}
            if "seizure" in cues.flags(clause).negated_kinds:
                return {**out, "kind": "seizure", "status": "did_not_happen"}
            return {**out, "kind": "note", "status": "happened", "why": "negation unclear"}
        if ms == "unsure":
            if seizure_word and sc not in {"did_not_happen", "not_about_child", "old_history", "hypothetical"}:
                return {**out, "kind": "seizure", "status": "happened", "certainty": "unsure"}
            return {**out, "kind": "note", "status": "happened" if seizure_word else ms, "why": "model unsure, cues disagree"}
        # hypothetical, someone else, old history: never counted
        return {**out, "kind": "note", "status": ms, "why": f"model says {ms}"}

    if seizure_word and sc == "happened" and not (mk in {"dose_event", "med_statement", "doctor_question"} and mkp >= FLOOR):
        return {**out, "kind": "note", "status": "happened", "ask": "kind", "why": f"model says {mk}"}

    # ---- other kinds
    if mk == "none" or mkp < FLOOR:
        kind = kc
    elif kc in {"none", mk} or mkp >= 0.75:
        kind = mk
    else:
        kind = kc
    status = ms if msp >= FLOOR else sc
    if kind == "seizure":  # cues alone named a seizure the model did not
        status = sc
    fl = cues.flags(clause)
    if status in {"happened", "unsure"} and fl.named_other:
        status = "not_about_child"  # "nora had a meltdown": the model can't know her name, the family setup does
    if status == "did_not_happen" and sc == "happened" and kind != "seizure" and kind not in fl.negated_kinds:
        status = "happened"  # "he did have a meltdown though": no negation in her words
    if sc == "hypothetical" and status in {"happened", "unsure"} and _ALMOST.search(clause):
        status = "hypothetical"  # "we almost used the valtoco", "she said he might be extra sleepy"
    if status == "unsure" and sc == "happened" and kind not in {"seizure", "none"} and not cues.UNSURE.search(clause):
        status = "happened"  # the model hedged, her words don't: "gave him the morning dose AGAIN"
    if kind == "med_statement" and not find_drug(clause)[1] and not re.search(r"\b(?:dose|doses|meds?|medicine|medication|mg|ml)\b", clause, _I):
        kind = "none"  # "landed on his wrist" names no medicine
    if kind == "doctor_question" and not cues._DOCQ.search(clause) and not _QUESTION_SHAPE.search(clause):
        kind = "none"  # "kept asking if she was going to die" is not a question for the doctor
    if kind == "fall" and not any(h.kind == "fall" for h in cues.kind_hits(clause)):
        kind = "none"  # a fall is counted only when her words name one: "hold his head up" is not a fall
    if status == "not_about_child" and sc == "happened" and (cues.flags(clause).child_object or kind in {"dose_event", "med_statement"}):
        status = "happened"  # "my husband gave him his meds twice", "I gave the valtoco at 3 min": about the child
    if status in {"hypothetical", "not_about_child", "old_history"}:
        if kind == "doctor_question":
            status = "happened"
        elif kind != "none":
            return {**out, "kind": "note", "status": status, "why": f"model says {status}"}
    return {**out, "kind": kind, "status": status, "certainty": "unsure" if status == "unsure" else "sure"}


# ---------------------------------------------------------------- reading

def read_turn(messages: list[dict], tz: str, boundary: int = 4, prior_text: str = "", household: tuple = ()) -> dict:
    token = cues.HOUSEHOLD.set(tuple(household))
    try:
        return _read_turn(messages, tz, boundary, prior_text)
    finally:
        cues.HOUSEHOLD.reset(token)


def _read_turn(messages: list[dict], tz: str, boundary: int = 4, prior_text: str = "") -> dict:
    """messages: [{id, body, anchor_at (datetime), time_source, crisis(bool)}] in server order.
    prior_text: her texts from the last half hour before this turn, used only as context for words like
    "nothing since then" or "a bigger one at 5", never filed again."""
    model = get_model()
    rows: list[dict] = []
    for msg in messages:
        body = msg["body"]
        cls = split_clauses(body)
        if not cls:
            continue
        whole = cues.intent_cue(body)
        gap = re.search(r"[.!?]\s+\w", body.strip())
        if whole in {"correct", "remove", "undo"} and len(body.split()) <= 14 and len(cls) > 1 \
                and not (gap and _DAY_WORD.search(body.strip()[gap.end() - 1:])):
            # "not a seizure, it was a fall" is one correction; "that was yesterday. today he's had none" is two things
            # "not a seizure, it was a fall" is one correction, not a zero and a fall
            cls = [Clause(text=body.strip(), start=0, end=len(body.strip()))]
        preds = None
        if model is not None:
            try:
                preds = model.predict([(c.text, body) for c in cls])
            except Exception:  # noqa: BLE001
                preds = None
        for i, c in enumerate(cls):
            cue = cues.cue_predict(c.text, body + "\n" + prior_text)
            mp = preds[i] if preds else None
            d = decide(c.text, mp, cue)
            if d["intent"] == "log" and cues.MAYBE_SEIZURE.search(c.text) and not cues.SEIZURE_WORD.search(c.text):
                d = {**d, "kind": "note", "status": "happened", "ask": "kind", "why": "sounds like a misheard seizure word"}
            elif d["intent"] == "log" and cues.STATE.search(c.text) and d["kind"] in {"sleep", "none", "note", "mood_behavior"}:
                d = {**d, "kind": "none", "status": "happened", "state": True, "why": "a state at the time, not an event"}
            elif d["intent"] == "log" and d["status"] == "did_not_happen" and d["kind"] not in {"seizure", "fall"}:
                d = {**d, "kind": "none", "status": "happened", "why": "a negated detail (no fever), not an event"}
            if gates.is_crisis(c.text):
                d = {**d, "intent": "skip", "why": "crisis words stay out of the record"}
            elif d["intent"] == "log" and d["kind"] in {"none", "note"} and cues.META.search(c.text) \
                    and not cues.kind_hits(c.text):
                d = {**d, "intent": "skip", "why": "about the texting, not the day"}
            elif cues.flags(c.text).parent_subject and d["kind"] in {"none", "note", "mood_behavior", "sleep", "illness"} \
                    and not re.search(r"\b(?:he|him|his|sam)\b", c.text, _I):
                d = {**d, "intent": "skip", "why": "about the parent"}
            rows.append({"m": msg["id"], "clause": c, "body": body, "msg": msg, "i": len(rows),
                         "model": _slim(mp), "cue": cue, "d": d})

    _inherit_status(rows)
    for k in range(1, len(rows)):
        r, p = rows[k], rows[k - 1]
        if r["m"] == p["m"] and p["d"].get("intent") == "skip" and p["d"].get("why") == "about the parent" \
                and r["d"]["intent"] == "log" and r["d"]["kind"] in {"mood_behavior", "sleep", "none", "note"} \
                and not cues._CHILD_REF.search(r["clause"].text) and len(r["clause"].text.split()) <= 4:
            r["d"] = {**r["d"], "intent": "skip", "why": "about the parent"}  # "I'll try again in the morning. so tired"

    items: list[dict] = []
    groups: list[dict] = []
    last_event: dict | None = None
    fixed_msgs: set = set()
    advice_msgs: set = set()
    for r in rows:
        d = r["d"]
        c: Clause = r["clause"]
        if d["intent"] == "skip":
            continue
        if d["intent"] == "chat":
            items.append({"type": "chat", "text": c.text, "m": r["m"], "pos": r["i"]})
            continue
        if d["intent"] == "correct" and last_event is not None and last_event["m"] == r["m"] and (
                (r["cue"]["intent"] == "log" and last_event["kind"] not in {"seizure", "none"})
                or (last_event["kind"] != "none" and not _FIX_WORD.search(c.text))):
            # "nurse said it was NOT a seizure" after a fall, "it was about a minute and a half" after a seizure
            # "he tripped in the hallway, nurse said it was NOT a seizure": said about the fall, not a fix
            last_event["clauses"].append(c)
            last_event["rows"].append(r)
            continue
        if d["intent"] != "log":
            it = _intent_item(d["intent"], r, tz, boundary)
            if d["intent"] == "remove" and not it["selector"].get("kind") and _BARE_NOT_HIM.match(c.text):
                # "I said SAW a kid have a seizure. not Sam.": the clause before names the kind
                prev = [p for p in rows if p["m"] == r["m"] and p["i"] < r["i"]]
                k = _selector(prev[-1]["clause"].text, r["msg"], tz, boundary).get("kind") if prev else None
                if k:
                    it["selector"]["kind"] = k
            items.append({**it, "pos": r["i"]})
            if d["intent"] in {"correct", "remove"}:
                fixed_msgs.add(r["m"])
            if d["intent"] == "advice":
                advice_msgs.add(r["m"])
                if groups and groups[-1]["m"] == r["m"] and groups[-1].get("orphan"):
                    groups.pop()  # "ok random question but what am i supposed to do if...": the lead-in of the question
            last_event = None
            continue
        attach = None
        own_cue = [h for h in cues.kind_hits(c.text) if h.kind != "note"]
        nwords = len(re.findall(r"[A-Za-z0-9']+", c.text))
        own_time = _has_time(c.text, r["msg"], tz, boundary)
        day_word = bool(_DAY_WORD.search(c.text))
        model_only = d["kind"] not in {"none", "seizure", "doctor_question", "med_statement"} and not cues.kind_hits(c.text) \
            and r["model"] is not None
        if r["m"] in advice_msgs and (d["kind"] in {"none", "note"} or model_only):
            continue  # "like pull him out first or hold his head up?": part of the question she asked
        earlier = "\n".join(x["body"] for x in rows if x["i"] < r["i"] and x["m"] != r["m"] and x["clause"].start == 0) \
            + "\n" + r["body"][:c.start] + "\n" + prior_text
        if r["m"] in fixed_msgs and not (d["kind"] == "seizure" and cues.SEIZURE_WORD.search(c.text)) and not day_word:
            continue  # "delete that. he's sound asleep, it was the dog": the reason for a fix, not a new event
        if not own_cue and cues.ANAPHOR.search(c.text) and own_time and cues.SEIZURE_WORD.search(earlier) \
                and not (last_event is not None and last_event["m"] == r["m"] and last_event["kind"] == "seizure"
                         and last_event["d"]["status"] == "happened"):
            # "and today just 1 at school", "and then a bigger one at 5:15": another seizure, named by reference
            g = {"m": r["m"], "kind": "seizure", "clauses": [c], "rows": [r],
                 "d": {**d, "kind": "seizure", "status": "happened", "certainty": "sure", "ask": None,
                       "why": "refers to a seizure named before"}}
            par = (last_event.get("enum_of") or last_event) if last_event is not None and last_event["kind"] == "seizure" \
                and last_event["d"]["status"] == "happened" else None
            od = _OTHER_DAY.search(c.text)
            if par is not None and _plural(par) and not cues.ANOTHER.search(c.text) and not od:
                g["enum_of"] = par  # "two seizures today. first one at school" / "2nd was at home at 4:45"
                g["d"] = {**par["d"], "ask": None, "why": "one of the seizures named before"}
            groups.append(g)
            last_event = g
            continue
        dc = _DAY_COUNT.match(c.text)
        sz0 = _last_seizure(groups, r["m"]) if dc and own_time and not own_cue and last_event is not None \
            and last_event["m"] == r["m"] else None
        if sz0 is not None:
            tok = (dc.group("n") or dc.group("n2")).lower()
            n = _DC_WORDS[tok] if tok in _DC_WORDS else int(tok)
            g = {"m": r["m"], "kind": "seizure", "clauses": [c], "rows": [r],
                 "d": {**sz0["d"], "kind": "seizure", "status": "happened" if n else "did_not_happen", "certainty": "sure",
                       "ask": None, "why": "a count for another day"}}
            if n:
                g["count_n"] = n
            groups.append(g)
            last_event = g
            continue
        if last_event is not None and last_event["m"] == r["m"]:
            prev = last_event["clauses"][-1]
            same_sentence = not _gap(r["body"], prev, c)
            seizure_before = last_event["kind"] == "seizure" and last_event["d"]["status"] == "happened"
            sz = _last_seizure(groups, r["m"])
            if cues.NOT_A_SEIZURE.search(c.text) and last_event["kind"] not in {"seizure", "none"} \
                    and last_event["d"]["status"] == "happened" and d["kind"] in {"none", "note", "fall", "seizure"}:
                attach = last_event  # "not a sezure he just rolled off": said about the fall
            elif sz is not None and d["kind"] in {"mood_behavior", "sleep", "none", "note", "illness"} and not day_word \
                    and (cues.AFTER_EVENT.search(c.text) or (cues.POSTICTAL.search(c.text) and not own_time)):
                attach = last_event = sz  # "he was pale and sleepy after", "tired after but ok"
            elif d["kind"] == "fall" and seizure_before and same_sentence and (cues.DURING_IT.search(c.text) or (
                    not own_time and not _plural(last_event)
                    and not re.search(r"\b(?:again|another|also|later|earlier|before|after\s+that|then|at|in)\b", c.text, _I))):
                attach = last_event  # "he fell off the bench when it started": part of the seizure
            elif sz is not None and d["kind"] == "illness" and _TAG_ER.search(c.text) \
                    and not any(h.kind == "illness" for h in cues.kind_hits(_TAG_ER.sub(" ", c.text))):
                attach = last_event = sz  # "called 911", "ambulance took him to the ER": what happened with the seizure
            elif last_event["kind"] == "doctor_question" and same_sentence:
                attach = last_event
            elif seizure_before and not own_cue and (cues.ANAPHOR.search(c.text) or cues.COUNT_TAIL.search(c.text)):
                parent = last_event.get("enum_of") or last_event
                od = _OTHER_DAY.search(c.text)
                new_day = bool(od) and od.group(0).lower() not in " ".join(x.text for x in parent["clauses"]).lower()
                another = cues.ANOTHER.search(c.text) and (not _plural(parent) or (not last_event.get("enum_of") and not same_sentence))
                if not another and not same_sentence and _plural(parent) and re.search(r"\b(?:then|and\s+then|later|after\s+that)\W*$", r["body"][:c.start], _I):
                    another = True  # "3 or 4 at school today. Then one at home during dinner": one more, not one of them
                if cues.ANAPHOR.search(c.text) and own_time and (another or new_day):
                    # "then he had another one at breakfast", "monday 3 ... tuesday 1 at bedtime": a seizure of its own
                    g = {"m": r["m"], "kind": "seizure", "clauses": [c], "rows": [r],
                         "d": {**parent["d"], "kind": "seizure", "status": "happened", "certainty": "sure", "ask": None,
                               "why": "another seizure, named by reference"}}
                    groups.append(g)
                    last_event = g
                    continue
                if cues.ANAPHOR.search(c.text) and _has_time(c.text, r["msg"], tz, boundary) and _plural(parent):
                    # "2 seizures today, one at lunch and one at dinner": each "one" is a seizure of its own
                    g = {"m": r["m"], "kind": "seizure", "clauses": [c], "rows": [r], "enum_of": parent,
                         "d": {**parent["d"], "kind": "seizure", "status": "happened", "ask": None, "why": "one of the seizures named before"}}
                    groups.append(g)
                    last_event = g
                    continue
                attach = last_event  # "only one seizure, a short one in the car around 4", "honestly lost count"
            elif d["kind"] == "none" and d["status"] in {"happened", "unsure"} and (same_sentence or not own_time) \
                    and not (last_event["d"]["status"] in _NOT_COUNTED and cues._CHILD_SUBJ.search(c.text)):
                attach = _detail_target(groups, last_event, c.text)  # "20 sec maybe", "his right arm was jerking"
            elif d["kind"] == "seizure" and d["status"] == "did_not_happen" and last_event["kind"] == "seizure" \
                    and last_event["d"]["status"] == "did_not_happen" and not day_word:
                attach = last_event  # "no seizures today!! first seizure free day in a week" is one zero
            elif d["kind"] == last_event["kind"] and (d["status"] == last_event["d"]["status"]
                                                      or {d["status"], last_event["d"]["status"]} <= {"happened", "unsure"}) and (
                    (same_sentence and d["kind"] in _MERGE_KINDS
                     and (d["kind"] != "fall" or not re.search(r"\b(?:again|another|second|twice|more)\b", c.text, _I))
                     and not (own_time and _group_has_time(last_event, tz, boundary)))
                    or (d["kind"] == "mood_behavior" and not own_time and not day_word)
                    or (d["kind"] == "sleep" and not day_word and not re.search(r"\bnap", c.text, _I))
                    or (same_sentence and d["kind"] == "dose_event" and not _dose_type(c.text))
                    or (same_sentence and d["kind"] == "med_statement" and not find_drug(c.text)[1])):
                attach = last_event  # "slept terribly. up at 1, up again at 2:30" is one night
            elif model_only and not day_word:
                attach = _detail_target(groups, last_event, c.text)  # the model alone named it: a detail of the event before
                attach.setdefault("time_text", " ".join(x.text for x in attach["clauses"]))  # its words don't re-time the event
            elif same_sentence and d["kind"] == "note" and d["status"] == "happened" and not own_cue \
                    and not cues.kind_hits(c.text) and last_event["d"]["status"] == "happened":
                attach = last_event  # "fell off the swing and chipped his front tooth"
            elif d["kind"] in {"none", "note"} and d["status"] == "happened" and not d.get("ask") and nwords <= 6 \
                    and not cues.kind_hits(c.text) and not _has_time(c.text, r["msg"], tz, boundary):
                attach = last_event  # "he's ok", "first time in a week": said about the event, not an event
        elif last_event is not None and ((d["kind"] == "none" and d["status"] == "happened" and nwords <= 5)
                                         or (d["kind"] == "none" and d["status"] == "happened" and not own_time
                                             and not cues.kind_hits(c.text))
                                         or (model_only and not day_word)):
            attach = last_event  # "at lunch" sent as its own text
        if attach is not None:
            if "time_text" not in attach and own_time and attach["kind"] != "none" and _fine_time(attach, tz, boundary):
                attach["time_text"] = " ".join(x.text for x in attach["clauses"])  # "seizure at 1:15 ... home around 6"
            attach["clauses"].append(c)
            attach["rows"].append(r)
            continue
        if d.get("state") and last_event is not None and last_event["m"] == r["m"]:
            last_event["clauses"].append(c)  # "hes asleep on the couch now": how he is, said about the day
            last_event["rows"].append(r)
            continue
        if d["kind"] == "none":
            # a fragment with nothing before it: keep it with the next event, or as a note
            groups.append({"m": r["m"], "kind": "none", "d": d, "clauses": [c], "rows": [r], "orphan": True})
            last_event = groups[-1]
            continue
        g = {"m": r["m"], "kind": d["kind"], "d": d, "clauses": [c], "rows": [r]}
        if not own_time and _AFTER_THAT.search(c.text) and groups and groups[-1]["m"] == r["m"] \
                and _group_has_time(groups[-1], tz, boundary):
            g["time_text"] = " ".join(x.text for x in groups[-1]["clauses"])  # "and then after that he only wanted toast"
        if groups and groups[-1]["m"] == r["m"] and not _gap(r["body"], groups[-1]["clauses"][-1], c):
            p = groups[-1]
            plain_before = (p.get("orphan") and p["kind"] == "none") or \
                (p["kind"] == "note" and p["d"]["status"] == "happened" and not p["d"].get("ask")
                 and not any(cues.kind_hits(x.text) for x in p["clauses"]))
            if p.get("orphan") and p["kind"] == "none" or (plain_before and d["status"] in _NOT_COUNTED):
                # "for context, his first seizure..." / "sleepover saturday and im terrified he'll have one"
                o = groups.pop()
                ot = " ".join(x.text for x in o["clauses"])
                if own_time and not _DAY_WORD.search(ot) and not _OTHER_DAY.search(ot):
                    g["time_text"] = c.text  # "wiped the rest of the afternoon and then refused dinner": dinner
                g["clauses"] = o["clauses"] + g["clauses"]
                g["rows"] = o["rows"] + g["rows"]
        elif groups and groups[-1].get("orphan") and groups[-1]["m"] == r["m"] and groups[-1]["kind"] == "none" \
                and (not _has_time(" ".join(x.text for x in groups[-1]["clauses"]), r["msg"], tz, boundary)
                     or not any(x["m"] == r["m"] for x in groups[:-1])):
            o = groups.pop()  # a lead-in sentence joins the event after it: "tuesday was a mess. seizure after breakfast"
            g["clauses"] = o["clauses"] + g["clauses"]
            g["rows"] = o["rows"] + g["rows"]
        elif groups and groups[-1]["m"] == r["m"] and groups[-1]["kind"] == "note" and d["kind"] in {"med_statement", "dose_event"} \
                and len(groups[-1]["clauses"]) == 1 and _PRO_LEAD.search(groups[-1]["clauses"][0].text):
            o = groups.pop()  # "neuro called back this afternoon. we're bumping the clobazam": who said it, not a note
            g["clauses"] = o["clauses"] + g["clauses"]
            g["rows"] = o["rows"] + g["rows"]
        groups.append(g)
        last_event = g

    groups = _settle_enumerations(groups)

    for msg_i, msg in enumerate(messages):
        if not gates.emergency_seizure(msg.get("body") or ""):
            continue
        mrows = [r for r in rows if r["msg"] is msg]
        if not mrows or any(g["kind"] == "seizure" and g["d"]["status"] == "happened" and g["m"] == mrows[0]["m"] for g in groups):
            continue
        r = next((r for r in mrows if gates._SEIZURE.search(r["clause"].text)), None)
        if r is None:
            continue
        # "called 911 he wont stop seizing", "seizure started 5 min ago still going gave diastat": always a seizure
        groups = [g for g in groups if not (g["kind"] in {"note", "none"} and r in g["rows"])]
        groups.append({"m": r["m"], "kind": "seizure", "clauses": [r["clause"]], "rows": [r],
                       "d": {**r["d"], "kind": "seizure", "status": "happened", "certainty": "sure", "ask": None,
                             "why": "the safety gate saw a seizure happening"}})
        groups.sort(key=lambda g: g["rows"][0]["i"])

    carried: dict[int, dict] = {}
    for g in groups:
        if g["kind"] == "none":
            words = " ".join(c.text for c in g["clauses"])
            if cues.is_chat(words) or len(re.findall(r"[a-z0-9]+", words, _I)) < 2:
                continue
            g["kind"] = "note"
        item = _log_item(g, tz, boundary, carried)
        if item:
            item["pos"] = g["rows"][0]["i"]
            items.append(item)
    for it in items:
        if it.get("type") == "log" and it["kind"] == "dose_event" and it["fields"].get("dose_event") == "rescue":
            for s2 in items:
                if s2.get("type") == "log" and s2["kind"] == "seizure" and s2["m"] == it["m"] and not s2.get("zero"):
                    s2["fields"]["tags"] = sorted(set(s2["fields"].get("tags") or []) | {"rescue"})
                    if not it["fields"].get("part") and s2["fields"].get("part") \
                            and it["fields"].get("date_start") in {None, s2["fields"].get("date_start")}:
                        for k in ("date_start", "date_end", "part", "precision"):
                            it["fields"][k] = s2["fields"].get(k)  # "gave the valtoco at 3 min": during the seizure
    for it in list(items):
        if it.get("type") == "log" and it["kind"] == "dose_event":
            drugs = _all_drugs(it.get("words") or "")
            for txt, key in drugs[1:]:
                twin = {**it, "fields": {**it["fields"], "drug_text": txt, "drug_key": key}}
                items.append(twin)  # "kep + cloba givn 8:30": a dose of each
            if len(drugs) > 1:
                it["fields"]["drug_text"], it["fields"]["drug_key"] = drugs[0]
    by_id = {m["id"]: m for m in messages}
    for it in list(items):
        if it.get("type") != "log" or not it.get("zero") or it["kind"] not in {"seizure", "fall"}:
            continue
        pm = _DAY_PAIR.search(it.get("words") or "")
        msg = by_id.get(it["m"])
        if not pm or msg is None:
            continue
        days = []
        for w in (pm.group("a"), pm.group("b")):
            w = _SHORT_DAY.get(w.lower(), w)
            ref = resolve(w, _anchor(msg), tz, mode="log", boundary=boundary, default=None)
            if ref.date_start:
                days.append(ref.date_start.isoformat())
        if len(days) != 2 or days[0] == days[1]:
            continue
        # "no seizures yesterday or today": a whole-day zero for each day, never one undated zero
        for k, d in enumerate(sorted(days)):
            tgt = it if k == 0 else {**it, "fields": dict(it["fields"])}
            tgt["fields"].update({"date_start": d, "date_end": d, "precision": "day", "part": None, "time_local": None,
                                  "scope": "day"})
            tgt["ask"] = None
            if k:
                items.append(tgt)
    items.sort(key=lambda it: it["pos"])
    for k, it in enumerate(items):
        v = _visit_item(it, by_id.get(it.get("m")), tz, boundary)
        if v:
            # "his appt is jan 5 and he had 3 seizures": the seizure must not take the appointment's day. Ask instead.
            borrowed = (it.get("fields") or {}).get("date_start")
            for o in items:
                if o is not it and o.get("type") == "log" and o.get("m") == it.get("m") and borrowed \
                        and borrowed != v["visit_date"] and (o.get("fields") or {}).get("date_start") == borrowed:
                    o["fields"].update({"date_start": None, "date_end": None, "precision": "undated", "part": None,
                                        "time_local": None})
                    o["ask"] = "day"
            items[k] = v

    clauses_out =[{"m": r["m"], "s": r["clause"].start, "e": r["clause"].end, "text": r["clause"].text,
                    "model": r["model"], "cue": r["cue"], "final": r["d"]} for r in rows]
    return {"version": READER_VERSION + ("+model:" + getattr(model, "version", "1") if model else "+rules-only"),
            "model": model is not None, "clauses": clauses_out, "items": items}


def _visit_item(it: dict, msg: dict | None, tz: str, boundary: int) -> dict | None:
    """A note that only states the next visit and its date ("his appointment is jan 5") sets the visit date,
    read forward from today, instead of filing a note on a past day. Anything else stays as it was."""
    if msg is None or it.get("type") != "log" or it.get("kind") != "note":
        return None
    words = (it.get("words") or "").strip(" .!")
    if not cues.VISIT_SET.search(words) or cues.VISIT_NOT.search(words):
        return None
    ref = resolve(words, _anchor(msg), tz, mode="appt", boundary=boundary, default=None)
    if not (ref.explicit and ref.date_start) or ref.date_end not in (None, ref.date_start):
        return None
    if ref.date_start <= _anchor(msg).astimezone(__import__("zoneinfo").ZoneInfo(tz)).date():
        return None  # past, or only a clock time: leave it as it was
    year = re.search(r"\b(20\d\d)\b", words)
    if year and int(year.group(1)) != ref.date_start.year:
        return None
    return {"type": "visit", "text": words, "m": it["m"], "pos": it.get("pos"), "sources": it.get("sources") or [],
            "visit_date": ref.date_start.isoformat(), "visit_text": words, "time_local": ref.time_local}


def _inherit_status(rows: list[dict]) -> None:
    """A clause right after one about someone else, or about old history, is usually about the same thing:
    "his little sister had a seizure, we're at urgent care with her now"."""
    for k in range(1, len(rows)):
        r, p = rows[k], rows[k - 1]
        if r["m"] != p["m"]:
            continue
        d, pd = r["d"], p["d"]
        if d["intent"] != "log" or pd["intent"] != "log" or d["status"] != "happened" \
                or d["kind"] in {"doctor_question", "dose_event", "med_statement"}:
            continue
        text = r["clause"].text
        about_other = pd.get("about_other") or (pd["status"] == "not_about_child" and cues.flags(p["clause"].text).other_subject)
        if pd["status"] == "not_about_child" and about_other and not cues._CHILD_SUBJ.search(text):
            r["d"] = {**d, "kind": "note", "status": "not_about_child", "about_other": True,
                      "ask": None, "why": "follows a clause about someone else"}
        elif pd["status"] == "old_history" and not _gap(r["body"], p["clause"], r["clause"]) and not _PRESENT.search(text):
            r["d"] = {**d, "kind": "note", "status": "old_history", "ask": None, "why": "same sentence as old history"}


_DETAIL_FOR_EVENT = re.compile(r"\b(?:\d+\s*(?:min|mins|minutes|sec|secs|seconds|s)\b|a\s+(?:full\s+)?minute|stopped|lasted|"
                               r"head|goose\s*egg|bump|bruise|cut|bleed|stitches|scraped|chin|lip|tongue)", _I)


def _detail_target(groups: list[dict], last_event: dict, text: str) -> dict:
    """A detail goes on the event before it, except that a length or an injury after a dose
    ("gave the valtoco at 3 min and it stopped around 4 min") belongs to the seizure."""
    if last_event["kind"] in {"dose_event", "med_statement"} and _DETAIL_FOR_EVENT.search(text):
        for g in reversed(groups):
            if g["m"] == last_event["m"] and g["kind"] in {"seizure", "fall"} and g["d"]["status"] == "happened":
                return g
    return last_event


def _dose_type(text: str) -> str | None:
    for name, pat in _DOSE_EVENT:
        if pat.search(text):
            return name
    return None


def _has_time(text: str, msg: dict, tz: str, boundary: int) -> bool:
    return bool(resolve(text, _anchor(msg), tz, mode="log", boundary=boundary, default=None).explicit)


def _all_drugs(text: str) -> list[tuple[str, str]]:
    from .quantities import DRUGS
    out, seen = [], set()
    for m in re.finditer(r"[a-z]+", text.lower()):
        k = DRUGS.get(m.group(0))
        if k and k not in seen and k not in {"midazolam", "diazepam"}:
            seen.add(k)
            out.append((m.group(0), k))
    return out


def _last_seizure(groups: list[dict], m) -> dict | None:
    for g in reversed(groups):
        if g["m"] == m and g["kind"] == "seizure" and g["d"]["status"] == "happened":
            return g
    return None


def _fine_time(g: dict, tz: str, boundary: int) -> bool:
    """The group already names a part of the day or a clock time."""
    ref = resolve(" ".join(c.text for c in g["clauses"]), _anchor(g["rows"][0]["msg"]), tz, mode="log", boundary=boundary, default=None)
    return bool(ref.explicit) and ref.precision in {"part_of_day", "approx_time", "minute"}


def _group_has_time(g: dict, tz: str, boundary: int) -> bool:
    return _has_time(" ".join(c.text for c in g["clauses"]), g["rows"][0]["msg"], tz, boundary)


def _plural(g: dict) -> bool:
    text = " ".join(c.text for c in g["clauses"])
    n = parse_count(text)
    if n is not None and n.min is not None:
        return (n.max or n.min) >= 2
    return bool(re.search(r"\b(?:seizures|szs|sz's|fits|convulsions|absences)\b", text, _I))


def _settle_enumerations(groups: list[dict]) -> list[dict]:
    """A plural seizure followed by "one at lunch and one at dinner": when the ones account for all of them,
    the ones are the entries. Otherwise they stay details of the one entry, timed by its own words."""
    for g in groups:
        kids = [k for k in groups if k.get("enum_of") is g]
        if not kids:
            continue
        text = " ".join(c.text for c in g["clauses"])
        n = parse_count(text)
        exact = n is not None and n.min == len(kids) and (n.max is None or n.max == n.min)
        if len(kids) >= 2 and (exact or ((n is None or n.min is None) and not _VAGUE_COUNT.search(text))):
            g["dropped"] = True
            shared = [(r, c) for k in kids for r, c in zip(k["rows"], k["clauses"]) if _SHARED.match(c.text)]
            for k in kids:
                k["ctx"] = (g["rows"], g["clauses"])
                k["time_text"] = text + " " + " ".join(c.text for c in k["clauses"] if not _SHARED.match(c.text))
                for r, c in shared:  # "both about 20 sec" describes each of them
                    if c not in k["clauses"]:
                        k["clauses"] = k["clauses"] + [c]
                        k["rows"] = k["rows"] + [r]
            continue
        g["time_text"] = text
        for k in kids:
            g["clauses"] = g["clauses"] + k["clauses"]
            g["rows"] = g["rows"] + k["rows"]
            k["dropped"] = True
    return [g for g in groups if not g.get("dropped")]


def _slim(p: dict | None) -> dict | None:
    if not p:
        return None
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items() if not k.endswith("_probs")}


def _src(rows: list[dict], clauses: list[Clause]) -> list[dict]:
    return [{"m": r["m"], "s": c.start, "e": c.end, "text": c.text} for r, c in zip(rows, clauses)]


def _anchor(msg: dict) -> datetime:
    return msg["anchor_at"]


# ------------------------------------------------------------- log items

def _time_for(kind: str, text: str, msg: dict, tz: str, boundary: int, carried: dict) -> dict:
    text = _REPORTED_TODAY.sub(" ", text)  # "nobody told me till today": when she heard, not when it happened
    default = "today"
    if kind == "sleep" and not re.search(r"\bnap", text, _I) and not re.search(r"\b(?:then|after(?:wards?)?|later)\b", text, _I):
        default = "last_night" if re.search(r"\b(?:slept|sleep|woke|night|bed)\b", text, _I) else "today"
    ref = resolve(text, _anchor(msg), tz, mode="log", boundary=boundary, default=default)
    if kind == "sleep" and ref.explicit and ref.part == "night" and ref.date_start and ref.precision == "part_of_day" \
            and not re.search(r"\b(?:tonight|tonite|today|yesterday|last\s+night|mon|tue|wed|thu|fri|sat|sun)", text, _I):
        local_h = _anchor(msg).astimezone(__import__("zoneinfo").ZoneInfo(tz)).hour
        if boundary <= local_h < 22:  # "rough night" said before 10 pm means the night just past
            from datetime import timedelta as _td
            ref.date_start = ref.date_end = ref.date_start - _td(days=1)
    t = ref.to_dict()
    t["text"] = ref.phrase or None
    prior = carried.get(msg["id"])
    day_word = bool(_DAY_WORD.search(text))
    if not ref.explicit and prior and prior.get("date_start"):
        t.update({"date_start": prior["date_start"], "date_end": prior["date_end"], "part": None,
                  "time_local": None, "precision": "day" if prior["date_start"] == prior["date_end"] else "range",
                  "text": prior.get("text"), "carried": True})
    elif ref.explicit and not day_word and prior and prior.get("date_start") and prior["date_start"] == prior["date_end"] \
            and t.get("precision") in {"part_of_day", "approx_time", "minute"}:
        # "yesterday ... then refused his bedtime meds": the part is new, the day carries
        t.update({"date_start": prior["date_start"], "date_end": prior["date_end"], "carried": True})
        h = int(t["time_local"][:2]) if t.get("time_local") else None
        if prior.get("part") == "night" and h is not None and 12 <= h < 17 and not re.search(r"\d\s*(?:a|p)\.?m?\b|\bpm\b|\bam\b", text, _I):
            # "last night ... up at 1": 1 am, the calendar day after
            from datetime import date as _date, timedelta as _td
            nd = (_date.fromisoformat(prior["date_start"]) + _td(days=1)).isoformat()
            t.update({"date_start": nd, "date_end": nd, "time_local": f"{h - 12:02d}{t['time_local'][2:]}", "part": "night"})
    today = resolve("", _anchor(msg), tz, boundary=boundary, default="today").date_start
    if ref.explicit and t.get("date_start") and t["date_start"] != today.isoformat() and t["precision"] != "undated" \
            and (day_word or not prior):
        carried[msg["id"]] = t  # "yesterday: 2 seizures, fell at the park" dates both
    elif ref.explicit and day_word and t.get("date_start") == today.isoformat():
        carried.pop(msg["id"], None)  # "last night ... this morning he ...": today again from here on
    if msg.get("time_source") == "untrusted":
        explicit_calendar = re.search(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d|\b\d{1,2}/\d{1,2}\b", text, _I)
        if not explicit_calendar:
            t.update({"date_start": None, "date_end": None, "precision": "undated", "ask": "day", "untrusted": True})
    if t.get("precision") == "undated" and not t.get("ask"):
        t["ask"] = "day"
    return t


def _duration(text: str, kind: str | None = None) -> Duration | None:
    vague = None
    for d in find_durations(text):
        if kind in {"seizure", "fall"} and (
                re.search(r"\b(?:nap(?:ped|ping|s)?|slept|sleep(?:ing|y)?|asleep|out\s+cold|groggy|tired|cried|crying|"
                          r"recover(?:ed|ing)?|wiped(?:\s+out)?|exhausted)\s+(?:for\s+)?(?:like\s+|about\s+|around\s+|almost\s+|over\s+)?$",
                          text[:d.start], _I)
                or re.match(r"\s*(?:after|afterwards?|later)\b", text[d.end:], _I)):
            continue  # "seizure around 8, he was asleep 2 hrs after": how long he slept, not how long it lasted
        if re.match(r"\s*(?:ago|later|after|before|in)\b", text[d.end:], _I) and not re.search(
                r"\b(?:nap(?:ped)?|slept|sleep|asleep)\s+(?:for\s+)?(?:like\s+|about\s+)?$", text[:d.start], _I) \
                or re.search(r"\b(?:every|in)\s*$", text[:d.start], _I):
            continue  # "20 min ago", "every 2 hours": a time or an interval; "napped 2 hrs after school" is a length
        if d.vague:
            vague = vague or d  # "a long one, ... around 4 min total": the number wins
            continue
        return d
    return vague


def _tags(text: str) -> list[str]:
    tags = []
    if _TAG_INJURY.search(text):
        tags.append("injury")
    if _TAG_ER.search(text):
        tags.append("er")
    if has_rescue_words(text):
        tags.append("rescue")
    if _TAG_ASLEEP.search(text):
        tags.append("asleep")
    return tags


def _scope_for_zero(text: str, t: dict) -> str:
    if re.search(r"\b(?:since|until|till|at\s+school|during|after|before|in\s+the\s+(?:morning|afternoon|evening)|in\s+(?:class|school)|while\s+(?:he\s+was\s+)?(?:at|in)|at\s+(?:his\s+)?(?:therapy|grandma'?s|church|practice)|"
                 r"this\s+(?:morning|afternoon|evening)|so\s+far|yet|at\s+(?:lunch|dinner|breakfast|school|daycare|camp))\b", text, _I):
        return "part"
    if t.get("part") or t.get("time_local"):
        return "part"
    if t.get("precision") not in {"day"}:
        return "part"  # a zero over a range or a vague date is never a whole-day zero
    return "day"


_DAY_NAME = (r"(?:yesterday|today|tonight|last\s+night|this\s+morning|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
             r"mon|tues?|wed|thur?s?|fri|sat|sun)")
_SHORT_DAY = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "thu": "thursday", "thur": "thursday",
              "thurs": "thursday", "fri": "friday", "sat": "saturday", "sun": "sunday"}
_DAY_PAIR = re.compile(rf"\b(?P<a>{_DAY_NAME})\s*(?:,|and|or|&|n|\+)\s*(?:also\s+)?(?P<b>{_DAY_NAME})\b", _I)


def _log_item(g: dict, tz: str, boundary: int, carried: dict) -> dict | None:
    rows, cls = g["rows"], g["clauses"]
    msg = rows[0]["msg"]
    text = " ".join(c.text for c in cls)
    idx = [r["i"] for r in rows]
    if len({r["m"] for r in rows}) == 1 and idx == list(range(idx[0], idx[0] + len(idx))):
        text = rows[0]["body"][cls[0].start:cls[-1].end]  # her words as written, joiners included
    d = dict(g["d"])
    kind = g["kind"]
    if kind == "none":
        kind = "note"
    status = d["status"]
    if status in {"hypothetical", "not_about_child", "old_history"} and kind != "doctor_question":
        kind, d["ask"] = "note", None  # never counted; kept as a note she can refile
    item = {"type": "log", "kind": kind, "status": status, "certainty": d.get("certainty", "sure"),
            "ask": d.get("ask"), "why": d.get("why"), "words": text, "sources": _src(rows, cls),
            "m": g["m"], "note_reason": None, "fields": {}, "fragment": bool(g.get("orphan"))}
    f = item["fields"]
    if kind == "note" and status in {"hypothetical", "not_about_child", "old_history"}:
        item["note_reason"] = status
    elif kind == "note" and d.get("ask") == "kind":
        item["note_reason"] = "maybe_seizure"
    if d.get("ask") == "was_it_child":
        item["note_reason"] = "maybe_other"  # not counted until she says it was him

    lead = rows[0]["body"][max(0, cls[0].start - 20):cls[0].start]
    tkind = kind
    if kind == "sleep" and re.search(r"\b(?:then|after(?:wards?)?|and)\W*$", lead, _I) and not _DAY_WORD.search(text):
        tkind = "sleep_after"  # "seizure at lunch, then he slept for an hour": the same day, not last night
    t = _time_for(tkind, g.get("time_text") or text, msg, tz, boundary, carried)
    if g.get("ctx"):
        # one of several seizures named together: show the sentence that named them with it
        crows, ccls = g["ctx"]
        item["sources"] = _src(crows, ccls) + item["sources"]
        item["words"] = " ".join(c.text for c in ccls) + " ... " + item["words"]
    if kind == "doctor_question":
        # a question is dated the day she asked it; its words are the record
        t = resolve("", _anchor(msg), tz, boundary=boundary, default="today").to_dict()
        t["text"] = None
        item["words"] = _DOC_LEAD.sub("", text).strip() or text
    f.update({"date_start": t["date_start"], "date_end": t["date_end"], "part": t["part"],
              "time_local": t["time_local"], "precision": t["precision"], "time_text": t.get("text"),
              "time_flags": t.get("flags") or []})
    future_change = t.get("ask") == "future" and kind in {"med_statement", "med"}  # "upping his keppra starting tomorrow"
    if t.get("ask") and kind not in {"doctor_question"} and status != "did_not_happen" and not item["ask"] and not future_change:
        item["ask"] = "day"
        item["day_ask"] = t.get("ask")
    if t.get("untrusted"):
        f["time_flags"] = sorted(set(f["time_flags"]) | {"phone_clock_untrusted"})

    dur = _duration(text, kind) if kind in {"seizure", "sleep", "mood_behavior", "fall", "note"} else None
    if dur:
        # a bound is not a length: "under 10 sec" keeps its words and its limit, never 10 s
        f.update({"duration_s": None if dur.bound else dur.seconds,
                  "duration_max_s": dur.seconds if dur.bound == "max" else dur.max_seconds, "duration_bound": dur.bound,
                  "duration_approx": 1 if dur.approx else 0, "duration_text": dur.text})

    if kind in {"seizure", "fall"}:
        if status == "did_not_happen":
            f.update({"count_min": 0, "count_max": 0, "count_text": text})
            f["scope"] = _scope_for_zero(text, t)
            item["status"] = "happened"
            item["zero"] = True
        else:
            c = parse_count(text)
            if g.get("count_n"):
                f.update({"count_min": g["count_n"], "count_max": g["count_n"], "count_text": text})
            elif c is not None:
                f.update({"count_min": c.min, "count_max": c.max, "count_text": c.text})
            elif (kind == "seizure" and re.search(r"\b(?:seizures|szs|fits|convulsions|absences)\b", text, _I)) \
                    or (kind == "fall" and cues.VAGUE_MANY.search(text)):
                f.update({"count_min": None, "count_max": None, "count_text": None})
            else:
                f.update({"count_min": 1, "count_max": 1, "count_text": None})
    if kind in {"seizure", "fall", "illness", "dose_event", "note"}:
        f["tags"] = _tags(text)
    rep = cues.flags(text).reporter
    if rep:
        f["reporter"] = rep

    if kind in {"dose_event", "med_statement"}:
        dose = parse_dose(text)
        drug_text, drug_key, _ = find_drug(text)
        f["drug_text"] = drug_text
        f["drug_key"] = drug_key
        dj = {"amount": dose.amount, "unit": dose.unit, "slots": dose.slots, "per_day": dose.per_day,
              "prn": dose.prn, "refuse": dose.refuse} if (dose.amount is not None or dose.slots or dose.refuse or dose.prn) else None
        f["dose_json"] = dj
        if kind == "dose_event":
            ev = None
            for name, pat in _DOSE_EVENT:
                if pat.search(text):
                    ev = name
                    break
            f["dose_event"] = ev or "given"
            if ev == "rescue":
                f["tags"] = sorted(set(f.get("tags") or []) | {"rescue"})
        else:
            kind = "med"
            item["kind"] = "med"
            change = None
            for name, pat in _MED_CHANGE:
                if pat.search(text):
                    change = name
                    break
            f["med_change"] = change or "restate"
            f["part"], f["time_local"] = None, None  # "morning and night" is the schedule, not when she said it
            if f["precision"] in {"part_of_day", "minute", "approx_time"}:
                f["precision"] = "day"
            explicit_day = bool(t.get("text")) and t.get("date_start") is not None and t.get("precision") in {"day", "part_of_day", "minute", "approx_time"}
            if change and explicit_day:
                f["confirmed"] = 1
            else:
                f["confirmed"] = 0
                if not drug_key and not dj:
                    f["confirmed"] = 0
                item["ask"] = item["ask"] or ("med_meaning" if drug_text else None)
            if t.get("date_start") is None:
                item["ask"] = item["ask"] or "day"
    return item


# ----------------------------------------------------------- intent items

_SPLIT_VALUE = re.compile(r"\b(?:was|were|is|should\s+(?:be|say|have\s+been)|meant|make\s+(?:that|it)|"
                          r"change\s+(?:that|it|the\s+\w+)\s+to|actually|i\s+meant|wrong\s+\w+\s*,?)\b", _I)
_BARE_NUM = re.compile(r"(?<![\d:/.])\b(?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b(?!\s*(?:min|mins|minutes|sec|secs|seconds|hours?|hrs?|mg|ml|am|pm|:|/))", _I)
_WORDN = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


_BARE_NOT_HIM = re.compile(r"^\W*not\s+(?:sam|him|sammy)\W*$", _I)


def _selector(text: str, msg: dict, tz: str, boundary: int) -> dict:
    sel: dict = {}
    hits = [h for h in cues.kind_hits(text) if h.kind not in {"note"}]
    if hits:
        sel["kind"] = "med" if hits[0].kind == "med_statement" else hits[0].kind
    ref = resolve(text, _anchor(msg), tz, mode="log", boundary=boundary, default=None)
    if ref.explicit:
        if ref.date_start:
            sel["date"] = ref.date_start.isoformat()
        if ref.part:
            sel["part"] = ref.part
    return sel


def parse_correction(text: str, msg: dict, tz: str, boundary: int) -> dict:
    new_kind, old_kind = cues.corrected_kinds(text)
    m = _SPLIT_VALUE.search(text)
    sel_text, val_text = (text[:m.start()], text[m.end():]) if m else ("", text)
    old_text = ""
    nm = re.search(r"\bnot\b", val_text, _I)
    if nm:
        val_text, old_text = val_text[:nm.start()], val_text[nm.end():]
    elif re.match(r"^\s*not\b", text, _I) and m:
        # "not a seizure, it was a fall"
        old_text, sel_text = sel_text, ""
    sel = _selector(sel_text + " " + old_text, msg, tz, boundary)
    if old_kind:
        sel["kind"] = "med" if old_kind == "med_statement" else old_kind
    changes: dict = {}
    if new_kind and new_kind != old_kind and (old_kind or new_kind in {h.kind for h in cues.kind_hits(val_text)}):
        # "not a seizure, he tripped and fell": both kinds named, the negated one is the old one
        changes["kind"] = "med" if new_kind == "med_statement" else new_kind
    if changes.get("kind") == "seizure" and cues.UNSURE.search(text):
        changes["certainty"] = "unsure"  # "not sure if it was a seizure" makes a possible one, never a counted one
    durs = [d for d in find_durations(val_text) if not d.vague]
    if durs:
        d = durs[0]
        changes["duration"] = {"duration_s": d.seconds, "duration_max_s": d.max_seconds, "duration_bound": d.bound,
                               "duration_approx": 1 if d.approx else 0, "duration_text": d.text}
    else:
        c = parse_count(val_text)
        if c is not None and c.min is not None:
            changes["count"] = {"count_min": c.min, "count_max": c.max, "count_text": c.text}
        else:
            bn = _BARE_NUM.search(val_text)
            if bn:
                n = int(bn.group("n")) if bn.group("n").isdigit() else _WORDN[bn.group("n").lower()]
                changes["count"] = {"count_min": n, "count_max": n, "count_text": bn.group(0)}
    ref = resolve(val_text, _anchor(msg), tz, mode="log", boundary=boundary, default=None)
    if ref.explicit and (ref.date_start or ref.part or ref.time_local):
        t = ref.to_dict()
        changes["time"] = {"date_start": t["date_start"], "date_end": t["date_end"], "part": t["part"],
                           "time_local": t["time_local"], "precision": t["precision"], "time_text": ref.phrase}
        if t["date_start"] is None:
            # "it was at dinner": keep the day, change the part
            changes["time"].pop("date_start")
            changes["time"].pop("date_end")
            changes["time"].pop("precision")
    if "count" in changes and "time" in changes and changes["time"].get("time_local"):
        changes.pop("count", None)
    if "count" not in changes and re.search(r"\b(?:one|a\s+(?:seizure|sz|short\s+one|small\s+one))\b", val_text, _I):
        changes["count_one"] = True  # "no seizures today" then "actually one at 4": the zero becomes one
    return {"selector": sel, "changes": changes}


def _intent_item(intent: str, r: dict, tz: str, boundary: int) -> dict:
    c: Clause = r["clause"]
    msg = r["msg"]
    base = {"type": intent, "text": c.text, "m": r["m"], "sources": [{"m": r["m"], "s": c.start, "e": c.end, "text": c.text}]}
    if intent == "correct":
        base.update(parse_correction(c.text, msg, tz, boundary))
    elif intent == "remove":
        base["all"] = bool(cues.CLEAR_ALL.search(c.text))
        base["selector"] = _selector(c.text, msg, tz, boundary)
    elif intent == "recall":
        ref = resolve(c.text, _anchor(msg), tz, mode="log", boundary=boundary, default="today")
        base["date_start"] = ref.date_start.isoformat() if ref.date_start else None
        base["date_end"] = ref.date_end.isoformat() if ref.date_end else None
        base["kind"] = _selector(c.text, msg, tz, boundary).get("kind")
    elif intent == "onepager":
        ref = resolve(c.text, _anchor(msg), tz, mode="appt", boundary=boundary, default=None)
        base["visit_date"] = ref.date_start.isoformat() if ref.explicit and ref.date_start else None
        base["visit_text"] = ref.phrase or None
    return base


# ------------------------------------------------------------ answers

def parse_answer(text: str, n_options: int) -> tuple[int | None, str]:
    """A typed reply to the open question: (option number or None, the rest of the text).
    0 means "not sure / leave it"."""
    t = (text or "").strip()
    m = _DIGIT_ONLY.match(t)
    if m and 1 <= int(m.group("n")) <= n_options and not re.match(r"\s*(?:min|sec|seizure|sz|mg|ml|am|pm|:|\d)", m.group("rest"), _I):
        return int(m.group("n")), m.group("rest").strip(" ,.-")
    if _YES.match(t):
        return 1, ""
    if _NO.match(t):
        return 2, ""
    if _NOT_SURE.match(t):
        return 0, ""
    return None, t


def is_stray_digit(text: str) -> bool:
    return bool(re.fullmatch(r"\s*\d\s*[.!]*\s*", text or ""))
