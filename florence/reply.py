"""Reply templates. Every readback is built from stored rows, never from the reading.

Rules: plain ASCII, lowercase, every save names the day, readback lines are not
numbered (only an open question uses digits).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from .quantities import dose_phrase
from .timeparse import PART_WORDS, describe_day  # noqa: F401

FIRST_TEXT = ("hi {parent}, i'm florence. text me how {child}'s day went, any way you like. "
              "i'll save it and show you what i saved. text undo anytime.")
STRAY_DIGIT = "what's the {d} for? i didn't save it."
OFF_TOPIC = "i can't help with that one. i keep {child}'s log and his page for the doctor."
CLEAR_REFUSED = "i won't clear {child}'s log from a text. to take back the last change, text undo."
ADVICE = "i can't give medical advice, that's one for his neurologist."
NOTHING_TO_UNDO = "nothing to undo."
UNDO_TOO_OLD = "the last change was over a day ago, so i didn't undo it. tell me what to fix, or tap fix in the log."
NO_TARGET = "i couldn't tell which entry you mean. tap fix on it in the log tab, or say the day, like 'the seizure tuesday'."
NO_CHANGE = "what should it say instead? like 'it was 3' or 'it was a fall'. or tap fix on it in the log tab."
FAILED = "i couldn't file that one. your text is kept, and i'll show it in the log as a note."
CHAT = {"thanks": "you're welcome. i'm here anytime.", "hi": "hi {parent}. text me how {child}'s day went.",
        "night": "good night, {parent}.", "default": "got it.",
        "help": ("text me how {child}'s day went in your own words, like '2 short seizures at lunch' or 'slept badly'. "
                 "i save it and show you what i saved. tap a saved line to see your words or fix it, or text undo. "
                 "the visit tab is the page for his neurologist.")}


def ascii_fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip()


def q(s: str, n: int = 60) -> str:
    s = ascii_fold(s)
    return '"' + (s if len(s) <= n else s[: n - 3].rstrip() + "...") + '"'


def day_of(e: dict, today: date) -> str:
    if not e.get("date_start"):
        return "no date yet"
    d0 = date.fromisoformat(e["date_start"])
    d1 = date.fromisoformat(e["date_end"] or e["date_start"])
    if d1 != d0:
        return f"{d0.strftime('%a %b').lower()} {d0.day} - {d1.strftime('%a %b').lower()} {d1.day}"
    return describe_day(d0, today)


def when_of(e: dict) -> str:
    if e.get("time_local"):
        hh, mm = map(int, e["time_local"].split(":"))
        ap = "am" if hh < 12 else "pm"
        h12 = hh % 12 or 12
        about = "about " if e.get("precision") == "approx_time" else ""
        return f"{about}{h12}:{mm:02d} {ap}" if mm else f"{about}{h12} {ap}"
    if e.get("part"):
        return PART_WORDS.get(e["part"], e["part"])
    return ""


def _count(e: dict, noun: str) -> str:
    lo, hi = e.get("count_min"), e.get("count_max")
    if lo is None:
        return f"{noun}s, {q(e.get('count_text') or e.get('words') or '', 30)}" if e.get("count_text") else f"{noun}s, no number given"
    if lo == 0:
        return f"no {noun}s"
    if hi is not None and hi != lo:
        return f"{lo} to {hi} {noun}s"
    return noun if lo == 1 else f"{lo} {noun}s"


def what_of(e: dict) -> str:
    k = e["kind"]
    tags = e.get("tags") or []
    if k == "seizure":
        s = _count(e, "seizure")
        if e.get("count_min") == 0:
            if e.get("scope") == "part":
                s += f" ({ascii_fold(e.get('count_text') or e.get('words'))})"
            return s
        if e.get("note_reason") == "maybe_other":
            s += " (not counted yet)"
        elif e.get("certainty") == "unsure":
            s = "possible " + s
        if e.get("duration_text"):
            s += ", " + ascii_fold(e["duration_text"])
        if "rescue" in tags:
            s += ", rescue medicine"
        if "injury" in tags:
            s += ", injury"
        if "er" in tags:
            s += ", er or 911"
        return s
    if k == "fall":
        s = _count(e, "fall")
        if "injury" in tags:
            s += ", injury"
        return s
    if k == "dose_event":
        ev = e.get("dose_event") or "given"
        drug = ascii_fold(e.get("drug_text") or "medicine")
        dj = e.get("dose_json") or {}
        amount = dose_phrase({"amount": dj["amount"], "unit": dj.get("unit")}) \
            if dj.get("amount") is not None and not dj.get("refuse") else ""  # the amount she typed, read back as typed
        if ev == "rescue":
            inside = ", ".join(x for x in (ascii_fold(e.get("drug_text") or ""), amount) if x)
            return f"rescue medicine given ({inside})" if inside else "rescue medicine given"
        label = {"missed": "missed dose", "late": "late dose", "extra": "extra dose", "refused": "refused dose",
                 "vomited": "threw up dose", "given": "dose"}.get(ev, "dose")
        return f"{label}: {drug} {amount}".rstrip()
    if k == "med":
        drug = ascii_fold(e.get("drug_text") or "medicine")
        dj = e.get("dose_json") or {}
        dose = dose_phrase(dj) if dj and not dj.get("refuse") else \
            dose_phrase(dj).strip() if dj.get("refuse") == "no_number" and dj.get("per_day") else ""  # "2x daily": twice a day
        ch = e.get("med_change")
        head = {"start": f"started {drug}", "stop": f"stopped {drug}", "change": f"{drug} changed"}.get(ch, drug)
        s = f"{head} to {dose}" if dose and ch == "change" else (f"{head} {dose}" if dose else head)
        if not e.get("confirmed"):
            s += " (not confirmed)"
        return s
    if k == "doctor_question":
        return "question for the doctor: " + q(e.get("words") or "", 80)
    if k == "note":
        reason = {"not_about_child": " (about someone else, not counted)", "hypothetical": " (a plan or what-if, not counted)",
                  "old_history": " (from the past, not counted)", "maybe_seizure": ""}.get(e.get("note_reason") or "", "")
        return "note: " + q(e.get("words") or "", 70) + reason
    return ascii_fold(e.get("words") or "")


def line(e: dict, today: date, with_day: bool = False) -> str:
    what = what_of(e)
    when = when_of(e)
    if e["kind"] in {"sleep", "food", "mood_behavior", "illness"}:
        what = ascii_fold(e.get("words") or "")
        when = ""
    s = what + (f", {when}" if when and e["kind"] not in {"doctor_question"} else "")
    if with_day:
        s = f"{day_of(e, today)}: {s}"
    return s


def saved(entries: list[dict], today: date) -> str:
    if not entries:
        return ""
    if len(entries) == 1:
        e = entries[0]
        if not e.get("date_start") and e["kind"] != "doctor_question":
            return f"saved: {line(e, today)}."
        if e["kind"] == "doctor_question":
            return f"saved for his next visit: {q(e.get('words') or '', 100)}"
        return f"saved: {day_of(e, today)}. {line(e, today)}."
    days = {e.get("date_start") for e in entries if e["kind"] != "doctor_question"}
    if len(days) == 1 and None not in days:
        head = f"saved {len(entries)} for {day_of(entries[0], today)}:"
        body = [f"- {line(e, today)}" for e in entries]
    else:
        head = f"saved {len(entries)}:"
        body = [f"- {line(e, today, with_day=e['kind'] != 'doctor_question')}" for e in entries]
    if len(body) > 6:
        body = body[:5] + [f"- and {len(body) - 5} more, in the log tab"]
    return "\n".join([head] + body)


def fixed(before: dict, after: dict, today: date) -> str:
    if after.get("status") == "retracted":
        return f"removed from the log: {day_of(before, today)}, {line(before, today)}. your text is kept."
    b, a = line(before, today), line(after, today)
    day = day_of(after, today)
    if day_of(before, today) != day:
        return f"fixed. was {day_of(before, today)}, now {day}: {a}. your first text is kept. text undo to switch it back."
    return f"fixed. {day}: was {b}, now {a}. your first text is kept. text undo to switch it back."


def undone(restored: list[dict], skipped: int, today: date) -> str:
    parts = []
    for r in restored[:3]:
        before, after = r["before"], r["after"]
        if before is None:
            parts.append(f"took back {day_of(after, today)}: {line(after, today)}")
        else:
            parts.append(f"{day_of(before, today)} is {line(before, today)} again")
    s = "undone. " + "; ".join(parts) + "." if parts else "undone."
    if len(restored) > 3:
        s += f" and {len(restored) - 3} more."
    if skipped:
        s += f" {skipped} entry changed since then, so i left it." if skipped == 1 else f" {skipped} entries changed since then, so i left them."
    return s


def question_text(prompt: str, options: list[dict]) -> str:
    return prompt + "\n" + "\n".join(f"{o['n']} {o['label']}" for o in options)


def recall(entries: list[dict], d0: date, d1: date, today: date) -> str:
    if d0 == d1:
        head = f"{describe_day(d0, today)}:"
        if not entries:
            return f"{head} nothing saved yet."
        lines = [f"- {line(e, today)}" for e in entries]
    else:
        head = f"{d0.strftime('%a %b').lower()} {d0.day} - {d1.strftime('%a %b').lower()} {d1.day}:"
        if not entries:
            return f"{head} nothing saved."
        lines = [f"- {line(e, today, with_day=True)}" for e in entries]
    if len(lines) > 8:
        lines = lines[:7] + [f"- and {len(lines) - 7} more, in the log tab"]
    return "\n".join([head] + lines)


def chat(text: str, parent: str, child: str) -> str:
    t = text.lower()
    from .cues import HELP
    if HELP.search(text):
        key = "help"
    elif re.search(r"\b(?:thanks|thank|thx|ty|tysm)\b", t):
        key = "thanks"
    elif re.search(r"\b(?:hi|hello|hey)\b", t):
        key = "hi"
    elif re.search(r"\b(?:night|gn|nite)\b", t):
        key = "night"
    else:
        key = "default"
    return CHAT[key].format(parent=parent.lower(), child=child.lower())


def visit_set(d: date, time_local: str | None = None) -> str:
    """'saved: neurology visit mon jan 5. it shows on the visit page.'"""
    day = d.strftime("%a %b ").lower() + str(d.day)
    when = ""
    if time_local:
        when = " at " + when_of({"time_local": time_local})
    return f"saved: neurology visit {day}{when}. it shows on the visit page."
