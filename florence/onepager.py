"""The doctor's one-pager. Every figure is computed from current revisions in one
read, with one cutoff, when the page opens."""
from __future__ import annotations

import re

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import record
from .db import parse_iso, unj
from .quantities import dose_phrase, parse_duration
from .reply import ascii_fold, when_of
from .timeparse import effective_day

WINDOW_DAYS = 28
MAX_SIDE = 14
MIN_SIDE = 7
MIN_COVERAGE = 0.7
FIRST_SHEET_SEIZURES = 6
SIDE_EFFECT_KINDS = {"sleep", "mood_behavior", "food"}  # what a neurologist asks about after a dose change


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def fmt_day(d: date, weekday: bool = False) -> str:
    s = d.strftime("%b ") + str(d.day)
    return (d.strftime("%a ") + s) if weekday else s


def fmt_range(a: date, b: date) -> str:
    if a == b:
        return fmt_day(a)
    if a.month == b.month:
        return f"{fmt_day(a)}-{b.day}"
    return f"{fmt_day(a)} - {fmt_day(b)}"


def dates_between(a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


# ---------------------------------------------------------------- coverage

def day_states(seizures: list[dict], days: list[date]) -> dict[date, str]:
    """reported, said_none, conflict or no_info for each day."""
    by_day: dict[date, list[dict]] = {}
    for e in seizures:
        if e["precision"] == "undated" or e["date_start"] != e["date_end"]:
            continue
        by_day.setdefault(_d(e["date_start"]), []).append(e)
    out = {}
    for d in days:
        es = by_day.get(d, [])
        pos = [e for e in es if e.get("count_min") != 0]
        zero = [e for e in es if e.get("count_min") == 0 and e.get("scope") == "day"]
        if pos and zero:
            out[d] = "conflict"
        elif pos:
            out[d] = "reported"
        elif zero:
            out[d] = "said_none"
        else:
            out[d] = "no_info"
    return out


def tally(seizures: list[dict], a: date, b: date) -> dict:
    """Totals over [a, b] that never turn uncertainty into an exact number."""
    exact_lo = exact_hi = 0
    vague: list[str] = []
    possible = 0
    straddle = 0
    for e in seizures:
        if e.get("count_min") == 0 or e["precision"] == "undated":
            continue
        s, t = _d(e["date_start"]), _d(e["date_end"])
        if t < a or s > b:
            continue
        if s < a or t > b:
            straddle += 1
            continue
        if e.get("certainty") == "unsure":
            possible += 1
            continue
        if e.get("count_min") is None:
            vague.append(ascii_fold(e.get("count_text") or e.get("words") or "seizures"))
            continue
        exact_lo += e["count_min"]
        exact_hi += e.get("count_max") or e["count_min"]
    return {"lo": exact_lo, "hi": exact_hi, "vague": vague, "possible": possible, "straddle": straddle}


def tally_text(t: dict) -> str:
    s = str(t["lo"]) if t["lo"] == t["hi"] else f"{t['lo']} to {t['hi']}"
    extra = []
    if t["vague"]:
        n = len(t["vague"])
        extra.append(f"plus {n} report{'s' if n > 1 else ''} without a number (\"{t['vague'][0]}\")")
    if t["possible"]:
        extra.append(f"plus {t['possible']} possible")
    return s + (" " + ", ".join(extra) if extra else "")


# --------------------------------------------------------------- medicines

def med_periods(meds: list[dict]) -> dict[str, list[dict]]:
    by: dict[str, list[dict]] = {}
    for e in meds:
        key = e.get("drug_key") or (e.get("drug_text") or "medicine").lower()
        by.setdefault(key, []).append(e)
    for k in by:
        by[k].sort(key=lambda e: (e["date_start"] or "9999", e["entry_id"]))
    return by


def _dose_words(e: dict) -> str:
    dj = e.get("dose_json")
    if dj and not dj.get("refuse") and (dj.get("amount") is not None or dj.get("slots")):
        return dose_phrase(dj)
    return '"' + ascii_fold(e.get("words") or "") + '"'


def _is_daily(e: dict) -> bool:
    dj = e.get("dose_json") or {}
    return not dj.get("prn") and e.get("drug_key") not in {"rescue", "diazepam", "midazolam"}


def comparison_changes(meds: list[dict]) -> list[dict]:
    return [e for e in meds if e.get("med_change") in {"change", "start", "stop"} and e.get("confirmed")
            and e["precision"] != "undated" and e["date_start"] == e["date_end"] and _is_daily(e)]


def _known_seconds(e: dict) -> int | None:
    """The length she gave, at its low end: "about 6 min" is 360, "over 5 min" is 300, "under 5 min" is none."""
    if e.get("duration_s") is not None:
        return e["duration_s"]
    if e.get("duration_bound") == "min" and e.get("duration_text"):
        d = parse_duration(e["duration_text"])
        return d.seconds if d and d.bound == "min" else None
    return None


def long_seizures(es: list[dict]) -> tuple[list[dict], int]:
    """Seizures she said lasted 5 minutes or more, and how many had no length."""
    long = [e for e in es if (_known_seconds(e) or 0) >= 300]
    unknown = sum(1 for e in es if _known_seconds(e) is None and e.get("duration_max_s") is None)
    return long, unknown


def cluster_days(seizures: list[dict], a: date, b: date) -> list[tuple[date, dict]]:
    """Days in [a, b] with 3 or more seizures by her own count."""
    out = []
    for d in dates_between(a, b):
        t = tally(seizures, d, d)
        if t["lo"] >= 3:
            out.append((d, t))
    return out


_PART_BUCKET = {"early_morning": "morning", "morning": "morning", "midday": "afternoon", "afternoon": "afternoon",
                "evening": "evening", "night": "night"}


def time_of_day(es: list[dict]) -> str:
    """Reports, not seizures, by when she said they happened. Unsaid times stay in their own bucket."""
    order = ["asleep", "morning", "afternoon", "evening", "night", "not given"]
    n = dict.fromkeys(order, 0)
    for e in es:
        if "asleep" in (e.get("tags") or []):
            b = "asleep"
        elif e.get("time_local"):
            h = int(e["time_local"].split(":")[0])
            b = "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 17 else "evening" if 17 <= h < 21 else "night"
        else:
            b = _PART_BUCKET.get(e.get("part") or "", "not given")
        n[b] += 1
    return ", ".join(f"{k} {v}" for k, v in n.items() if v) or "none reported"


# ------------------------------------------------------------------ trend

def _cell_count(t: dict) -> str:
    """What one day's square says: a number only when the texts gave one."""
    if t["hi"]:
        n = str(t["lo"]) if t["lo"] == t["hi"] else f"{t['lo']}-{t['hi']}"
        return n + ("+" if t["vague"] or t["possible"] else "")
    if t["vague"]:
        return "some"
    if t["possible"]:
        return "maybe"
    return ""


def trend(seizures: list[dict], states: dict[date, str], days: list[date], record_start: date, today: date) -> dict:
    """Four rows of seven days, oldest first. A day with no texts stays blank, never zero."""
    weeks = []
    for i in range(0, len(days), 7):
        ds = days[i:i + 7]
        cells = []
        for d in ds:
            t = tally(seizures, d, d)
            state = "before" if d < record_start else states[d]
            n = _cell_count(t) if state in {"reported", "conflict"} else ("0" if state == "said_none" else "")
            word = {"reported": f"{n} seizure{'' if n == '1' else 's'} reported", "said_none": "said no seizures",
                    "conflict": "conflicting reports", "no_info": "no seizure info", "before": "before the first text"}[state]
            cells.append({"day": d.day, "n": n, "state": state, "today": d == today,
                          "fill": "today: " if d == today else d.strftime("%a %b ").lower() + f"{d.day}: ",
                          "label": f"{fmt_day(d, weekday=True)}: {word}"})
        if ds[-1] < record_start:
            continue  # no texts yet that whole week: nothing to show, and never a zero
        info = sum(1 for d in ds if states[d] != "no_info")
        weeks.append({"range": fmt_range(ds[0], ds[-1]), "count": tally_text(tally(seizures, ds[0], ds[-1])) if info else "", "info_n": info,
                      "info": f"info on {info} of {len(ds)} days", "cells": cells})
    return {"weeks": weeks, "long": len(weeks) > 4,
            "starts": fmt_day(record_start) if days and days[0] < record_start else None}


def last_seizure(seizures: list[dict], today: date) -> dict:
    sure = [e for e in seizures if e.get("count_min") != 0 and e["precision"] != "undated"
            and e.get("certainty") != "unsure" and e["date_start"] == e["date_end"]]
    if not sure:
        return {"value": "none reported", "es": []}
    d = max(_d(e["date_start"]) for e in sure)
    gap = (today - d).days
    ago = "today" if gap == 0 else "yesterday" if gap == 1 else f"{gap} days ago"
    return {"value": f"{fmt_day(d, weekday=True)} ({ago})", "es": [e for e in sure if _d(e["date_start"]) == d]}


# ------------------------------------------------- her words, read at render
# Nothing here maps to a clinical class. The page groups and quotes the exact phrases she typed.
_DESCRIBED = re.compile(
    r"\b(?:staring spells?|star(?:ing|ed)(?: off| into space)?|blank(?:ed)? out|blank stare|zon(?:ed|ing) out|"
    r"shaking|shook|jerk(?:ing|ed|s|y)?|twitch(?:ing|ed|es)?|stiff(?:ened|ening)?(?!\s+neck)|rigid|went limp|"
    r"eyes? (?:fluttering|fluttered|rolling(?: back)?|rolled(?: back)?)|eye rolling|lip smacking|drool(?:ing|ed)?|"
    r"drop (?:seizure|attack)s?|tonic[- ]clonic|grand mal|petit mal|"
    r"convuls(?:ions?|ing|ed)|unresponsive|not responding)\b", re.I)
_NEGATED = re.compile(r"\b(?:no|not|without|wasn'?t|didn'?t|doesn'?t|isn'?t|don'?t|aren'?t|never|nothing\s+like|hardly|stopped)"
                      r"\s+(?:\w+\s+){0,2}$", re.I)
# her question, the doctor's words, or someone else: not a description of his seizure
_NOT_HIS = re.compile(r"\?\s*$|\b(?:dr|doctor|neuro(?:logist)?|nurse|teacher|sister|brother|i\s+was|from\s+the)\b", re.I)
_AFTER = re.compile(
    r"\b(?:after(?:wards?)?(?=\s*(?:$|[.,;!?]))|afterwards?\b|after (?:the|his|her|each|every|that) (?:seizure|episode)\b|"
    r"after it,? (?:he|she)\b|post[- ]?ictal)", re.I)
_AFTER_NOT = re.compile(r"\b(?:seiz\w*|episode|another|had\s+one)\b", re.I)
SAME_DAY_KINDS = {"illness", "sleep", "mood_behavior", "food"}


def described(es: list[dict]) -> tuple[dict, int]:
    """Her own descriptive phrases across seizure reports: {phrase: [entries]}, and how many reports had none."""
    groups: dict[str, list[dict]] = {}
    none = 0
    for e in es:
        found = []
        for text in re.split(r"(?<=[.?!])\s+", ascii_fold(e.get("words") or "")):
            if _NOT_HIS.search(text):
                continue
            for m in _DESCRIBED.finditer(text):
                if _NEGATED.search(text[:m.start()]):
                    continue
                k = " ".join(m.group(0).lower().split())
                if k not in found:
                    found.append(k)
        if not found:
            none += 1
        for k in found:
            groups.setdefault(k, []).append(e)
    return groups, none


def after_clause(text: str) -> str | None:
    """The clause of her text that says what happened after a seizure, word for word, or None."""
    m = _AFTER.search(text or "")
    if not m:
        return None
    a = max(text.rfind(c, 0, m.start()) for c in ".,;!?") + 1
    ends = [i for i in (text.find(c, m.end()) for c in ".;!?\n") if i != -1]
    b = min(ends) if ends else len(text)
    clause = re.sub(r"^(?:and|then|but)\s+", "", text[a:b].strip(), flags=re.I)
    # a question, the doctor's words, "before and after", or another seizure named after the cue: not an after-effect
    if text[b:b + 1] == "?" or _NOT_HIS.search(clause) or _AFTER_NOT.search(text[m.end():b]) \
            or re.search(r"\bbefore\s+and\s+$", text[:m.start()], re.I) or len(clause.split()) < 3:
        return None
    return clause


# -------------------------------------------------------------------- build

def build(conn, fam, now: datetime, window_days: int = WINDOW_DAYS) -> dict:
    tz = fam["tz"]
    today, local_now = effective_day(now, tz, fam["day_boundary"])
    end = today
    start = end - timedelta(days=window_days - 1)
    days = dates_between(start, end)
    allrows = record.active_entries(conn, fam["id"])
    msg_at = {r["id"]: r["anchor_at"] for r in conn.execute(
        "SELECT id, anchor_at FROM messages WHERE family_id=? AND direction='in'", (fam["id"],)).fetchall()}
    first = conn.execute("SELECT min(anchor_at) FROM messages WHERE family_id=? AND direction='in'", (fam["id"],)).fetchone()[0]
    record_start = effective_day(parse_iso(first), tz, fam["day_boundary"])[0] if first else today

    def src(e: dict) -> list[dict]:
        out = []
        for s in e.get("sources") or []:
            at = msg_at.get(s.get("m"))
            when = parse_iso(at).astimezone(ZoneInfo(tz)).strftime("%b %-d, %-I:%M %p").replace("AM", "am").replace("PM", "pm") if at else ""
            out.append({"text": s.get("text", ""), "at": when})
        return out

    def in_window(e: dict) -> bool:
        return e["precision"] != "undated" and _d(e["date_end"]) >= start and _d(e["date_start"]) <= end

    seizures = [e for e in allrows if e["kind"] == "seizure"]
    win_seizures = [e for e in seizures if in_window(e)]
    states = day_states(seizures, days)
    info_days = [d for d in days if states[d] != "no_info"]
    no_info = [d for d in days if states[d] == "no_info" and d >= record_start]
    before_record = [d for d in days if d < record_start]

    # ---- at a glance
    tot = tally(seizures, start, end)
    positives = [e for e in win_seizures if e.get("count_min") != 0]
    lengths = [e for e in positives if e.get("certainty") != "unsure"]
    longest = None
    if lengths and all(e.get("duration_s") is not None and not e.get("duration_max_s") and e.get("duration_bound") is None
                       for e in lengths):
        top = max(lengths, key=lambda e: e["duration_s"])
        longest = {"text": ascii_fold(top.get("duration_text") or ""), "date": fmt_day(_d(top["date_start"])), "src": src(top)}
    win_all = [e for e in allrows if in_window(e)]
    rescue = [e for e in win_all if e["kind"] == "dose_event" and e.get("dose_event") == "rescue"]
    rescue_dates = {e["date_start"] for e in rescue}
    rescue += [e for e in win_seizures if "rescue" in (e.get("tags") or []) and e["date_start"] not in rescue_dates]
    injuries = [e for e in win_all if "injury" in (e.get("tags") or [])]
    er = [e for e in win_all if "er" in (e.get("tags") or [])]
    missed = [e for e in win_all if e["kind"] == "dose_event" and e.get("dose_event") == "missed"]

    def glance_item(label, es):
        if not es:
            return {"label": label, "value": "none reported", "src": []}
        ds = sorted({_d(e["date_start"]) for e in es})
        return {"label": label, "value": f"{len(es)} ({', '.join(fmt_day(d) for d in ds[:3])}{'...' if len(ds) > 3 else ''})",
                "src": [s for e in es for s in src(e)]}

    last = last_seizure(seizures, today)
    if longest:
        longest_value, longest_src = f"\"{longest['text']}\" ({longest['date']})", longest["src"]
    else:
        known = [e for e in lengths if _known_seconds(e) is not None]
        missing = len(lengths) - len(known)
        if known:
            top = max(known, key=_known_seconds)
            longest_value = (f"\"{ascii_fold(top.get('duration_text') or '')}\" ({fmt_day(_d(top['date_start']))}), "
                             f"{missing} with no length")
            longest_src = src(top)
        else:
            longest_value, longest_src = ("no lengths given" if lengths else "none reported"), []
    clusters = cluster_days(seizures, start, end)
    glance = [
        {"label": "Seizures reported", "value": tally_text(tot), "src": [s for e in positives for s in src(e)]},
        {"label": "Last seizure", "value": last["value"], "src": [s for e in last["es"] for s in src(e)]},
        {"label": "Longest", "value": longest_value, "src": longest_src},
    ]
    if clusters:
        glance.append({"label": "Days with 3 or more",
                       "value": f"{len(clusters)} (" + ", ".join(fmt_day(d) for d, _ in clusters[:3]) + ("..." if len(clusters) > 3 else "") + ")",
                       "src": [s for d, _ in clusters for e in positives if _d(e["date_start"]) == d for s in src(e)]})
    groups, undescribed = described(lengths)
    if groups:
        ranked = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        glance.append({"label": "Described as",
                       "value": ", ".join(f"\"{k}\" {len(v)}" for k, v in ranked[:5])
                                + (f", {len(ranked) - 5} more" if len(ranked) > 5 else "")
                                + (f", {undescribed} not described" if undescribed else ""),
                       "src": [s for _, v in ranked for e in v for s in src(e)]})
    seizure_days = {e["date_start"] for e in lengths}  # sure reports only: a possible seizure feeds nothing here
    afters, seen_after = [], set()
    for e in sorted(win_all, key=lambda e: (e["date_start"], e["entry_id"]), reverse=True):
        if e.get("note_reason") or e.get("certainty") == "unsure" or e["date_start"] not in seizure_days:
            continue
        if e["kind"] != "seizure" and e["kind"] not in SAME_DAY_KINDS and e["kind"] != "note":
            continue
        clause = after_clause(ascii_fold(e.get("words") or ""))
        if clause and (clause, e["date_start"]) not in seen_after:
            seen_after.add((clause, e["date_start"]))
            afters.append((clause, e))
    if afters:
        glance.append({"label": "After a seizure",
                       "value": ", ".join(f"\"{c}\" ({fmt_day(_d(e['date_start']))})" for c, e in afters[:2])
                                + (f", {len(afters) - 2} more" if len(afters) > 2 else ""),
                       "src": [s for _, e in afters for s in src(e)]})
    glance += [
        {"label": "Time of day", "value": time_of_day(lengths), "src": []},
        glance_item("Rescue medicine", rescue),
        glance_item("Injuries", injuries),
        glance_item("911 or ER", er),
        glance_item("Missed doses", missed),
    ]

    # ---- medicines
    meds_all = [e for e in allrows if e["kind"] == "med"]
    periods = med_periods(meds_all)
    med_lines = []
    for key, es in periods.items():
        name = ascii_fold(es[-1].get("drug_text") or key).capitalize()
        dated = [e for e in es if e["precision"] != "undated"]
        parts = []
        prev = None
        for e in dated:
            ch = e.get("med_change")
            day = fmt_day(_d(e["date_start"]), weekday=True)
            if not e.get("confirmed") and ch != "restate":
                parts.append(f"{_dose_words(e)} on {day} (change not confirmed)")
            elif ch == "start":
                parts.append(f"started {_dose_words(e)} on {day}".replace('started ""', "started"))
            elif ch == "stop":
                parts.append(f"stopped on {day}")
            elif ch == "change":
                parts.append(f"changed to {_dose_words(e)} on {day}" if prev else f"{_dose_words(e)} from {day}")
            elif not e.get("confirmed"):
                parts.append(f"{_dose_words(e)} (said {fmt_day(_d(e['date_start']))}, change or not unclear)")
            else:
                parts.append(f"{_dose_words(e)}, as of {fmt_day(_d(e['date_start']))}")
            prev = e
        for e in es:
            if e["precision"] == "undated":
                parts.append(f"{_dose_words(e)} (no date given)")
        med_lines.append({"name": name, "text": ", ".join(parts), "src": [s for e in es for s in src(e)]})
    missed_line = ", ".join(f"{fmt_day(_d(e['date_start']))} {when_of(e)}".strip() for e in sorted(missed, key=lambda e: e["date_start"]))

    # ---- before and after each change
    changes = comparison_changes(meds_all)
    changes.sort(key=lambda e: e["date_start"])
    comparisons = []
    for i, c in enumerate(changes):
        cd = _d(c["date_start"])
        if cd < start - timedelta(days=MAX_SIDE) or cd > end:
            continue
        prev_gap = (cd - _d(changes[i - 1]["date_start"])).days - 1 if i > 0 else 10 ** 6
        next_gap = (_d(changes[i + 1]["date_start"]) - cd).days - 1 if i + 1 < len(changes) else 10 ** 6
        days_before = (cd - record_start).days
        days_after = (today - cd).days - 1  # today is excluded: it is not over
        n = min(MAX_SIDE, prev_gap, next_gap, days_before, days_after)
        name = ascii_fold(c.get("drug_text") or "medicine").lower()
        title = f"{fmt_day(cd)} {name} {'start' if c['med_change'] == 'start' else 'stop' if c['med_change'] == 'stop' else 'change'}"
        comp = {"title": title, "date": fmt_day(cd), "src": src(c)}
        if n < MIN_SIDE:
            comp["note"] = "too soon or too close to another change to compare"
            comparisons.append(comp)
            continue
        b0, b1 = cd - timedelta(days=n), cd - timedelta(days=1)
        a0, a1 = cd + timedelta(days=1), cd + timedelta(days=n)
        side_days = {"before": dates_between(b0, b1), "after": dates_between(a0, a1)}
        st = day_states(seizures, side_days["before"] + side_days["after"])
        sides = []
        for label, (x0, x1) in (("before", (b0, b1)), ("after", (a0, a1))):
            ds = side_days[label]
            info = sum(1 for d in ds if st[d] != "no_info")
            fx = sorted((e for e in allrows if e["kind"] in SIDE_EFFECT_KINDS and not e.get("note_reason")
                         and e["precision"] != "undated" and x0 <= _d(e["date_start"]) <= x1),
                        key=lambda e: (e["date_start"], e["entry_id"]), reverse=True)
            sides.append({"label": f"{n} days {label} ({fmt_range(x0, x1)})", "count": tally_text(tally(seizures, x0, x1)),
                          "info": f"info on {info} of {n} days", "coverage": info / n,
                          "also": [{"said": ascii_fold(e.get("words") or ""), "date": fmt_day(_d(e["date_start"])), "src": src(e)}
                                   for e in fx[:3]], "also_more": max(0, len(fx) - 3),
                          "also_more_src": [s for e in fx[3:] for s in src(e)]})
        comp["sides"] = sides
        comp["note"] = (f"{fmt_day(cd)} itself is left out."
                        if all(s["coverage"] >= MIN_COVERAGE for s in sides)
                        else "too many days without seizure info to compare")
        comparisons.append(comp)

    # ---- seizure list
    seizure_rows = []
    for e in sorted(positives, key=lambda e: (e["date_start"], e.get("time_local") or "", e["entry_id"]), reverse=True):
        t = when_of(e)
        if "asleep" in (e.get("tags") or []):
            t = ("asleep, " + t) if t and t != "night" else "asleep"
        notes = []
        if e.get("certainty") == "unsure":
            notes.append("possible")
        if e.get("count_min") is None:
            notes.append(f"count not given: \"{ascii_fold(e.get('count_text') or '')}\"")
        elif (e.get("count_max") or 1) > 1 or e["count_min"] > 1:
            notes.append(f"{e['count_min']}" + (f" to {e['count_max']}" if e.get("count_max") != e["count_min"] else "") + " seizures")
        for tag, label in (("rescue", "rescue medicine"), ("injury", "injury"), ("er", "911 or ER")):
            if tag in (e.get("tags") or []):
                notes.append(label)
        if e.get("reporter"):
            notes.append(f"reported by {e['reporter']}")
        d0, d1 = _d(e["date_start"]), _d(e["date_end"])
        said = ascii_fold(e.get("words") or "")
        same = []
        if d0 == d1:
            for o in win_all:
                if o["date_start"] != e["date_start"] or o["precision"] == "undated" or o.get("note_reason"):
                    continue
                if not (o["kind"] in SAME_DAY_KINDS or (o["kind"] == "dose_event" and o.get("dose_event") == "missed")):
                    continue
                ow = ascii_fold(o.get("words") or "")
                if ow and ow.lower() not in said.lower() and ow not in [x["said"] for x in same]:
                    same.append({"said": ow, "src": src(o)})
        seizure_rows.append({"date": fmt_range(d0, d1), "time": t or "not given",
                             "length": f"\"{ascii_fold(e['duration_text'])}\"" if e.get("duration_text") else "not given",
                             "said": said, "notes": notes, "same_day": same[:2], "src": src(e)})

    # ---- corrections that stay visible
    corrected = []
    corrected_ids = set()
    for e in win_all:
        hist = record.history(conn, e["entry_id"])
        kinds = [h["kind"] for h in hist]
        if len(set(kinds)) > 1 and "seizure" in kinds:
            first_kind = kinds[0]
            when = (fmt_day(_d(e["date_start"])) + (" " + when_of(e) if when_of(e) else ""))
            corrected.append(f"{when} was logged as a {_kind_word(first_kind)}. {fam['parent_name']} changed it to a {_kind_word(e['kind'])}.")
            corrected_ids.add(e["entry_id"])

    # ---- other things she mentioned
    other = []
    for kind, label in (("sleep", "Sleep"), ("illness", "Illness"), ("mood_behavior", "Mood and behavior"),
                        ("fall", "Falls"), ("food", "Eating"), ("note", "Notes")):
        es = [e for e in win_all if e["kind"] == kind and not e.get("note_reason")]
        if not es:
            continue
        es.sort(key=lambda e: e["date_start"], reverse=True)
        items = [{"date": fmt_day(_d(e["date_start"])), "corrected": e["entry_id"] in corrected_ids,
                  "said": ascii_fold(e.get("words") or ""), "src": src(e)} for e in es[:3]]
        other.append({"label": label, "n": len(es), "quotes": items, "more": max(0, len(es) - 3),
                      "more_src": [s for e in es[3:] for s in src(e)]})

    questions = [{"said": ascii_fold(e.get("words") or ""), "src": src(e)} for e in allrows
                 if e["kind"] == "doctor_question" and (e["precision"] == "undated" or _d(e["date_start"]) >= start)]
    questions.reverse()
    undated = [{"kind": _kind_word(e["kind"]), "said": ascii_fold(e.get("words") or ""), "src": src(e)}
               for e in allrows if e["precision"] == "undated" and e["kind"] not in {"doctor_question", "med"}
               and not e.get("note_reason")]  # notes about someone else, old history or worries stay off the page

    visit = _d(fam["visit_date"]) if fam["visit_date"] else None
    return {
        "child": fam["child_name"], "parent": fam["parent_name"], "age": fam["child_age"],
        "diagnoses": [d.strip() for d in (fam["diagnoses"] or "").split(",") if d.strip()],
        "visit": fmt_day(visit, weekday=True) + f", {visit.year}" if visit else None,
        "visit_date": visit.isoformat() if visit else None,
        "window": {"start": fmt_day(start), "end": fmt_day(end), "days": window_days},
        "as_of": local_now.strftime("%b %-d, %-I:%M %p").replace("AM", "am").replace("PM", "pm"),
        "coverage": {"info": len(info_days), "days": window_days,
                     "no_info": _collapse(no_info), "before_record": _collapse(before_record),
                     "conflict": [fmt_day(d) for d in days if states[d] == "conflict"],
                     "said_none": sum(1 for d in days if states[d] == "said_none")},
        "glance": glance, "meds": med_lines, "missed": missed_line, "comparisons": comparisons,
        "seizures": seizure_rows[:FIRST_SHEET_SEIZURES], "seizures_more": seizure_rows[FIRST_SHEET_SEIZURES:],
        "corrected": corrected, "other": other, "questions": questions, "undated": undated,
        "totals": tot, "states": {d.isoformat(): s for d, s in states.items()},
        "trend": trend(seizures, states, days, record_start, today),
    }


def _kind_word(k: str) -> str:
    return {"mood_behavior": "mood note", "dose_event": "dose", "med": "medicine", "doctor_question": "question"}.get(k, k)


def _collapse(ds: list[date]) -> str:
    """Nov 8, 14-15, 28"""
    if not ds:
        return ""
    runs: list[list[date]] = [[ds[0]]]
    for d in ds[1:]:
        if (d - runs[-1][-1]).days == 1:
            runs[-1].append(d)
        else:
            runs.append([d])
    out, month = [], None
    for r in runs:
        a, b = r[0], r[-1]
        s = (fmt_day(a) if a.month != month else str(a.day)) + (f"-{b.day if b.month == a.month else fmt_day(b)}" if b != a else "")
        month = b.month
        out.append(s)
    return ", ".join(out)


def reply_line(page: dict) -> str:
    child = page["child"].lower()
    when = f"for {page['visit'].split(',')[0].split(' ')[0].lower()}'s neurology visit" if page.get("visit") else "for his next visit"
    w = page["window"]
    cov = page["coverage"]
    return (f"{child}'s page {when}, {w['start'].lower()} - {w['end'].lower()}, {cov['info']} of {cov['days']} days "
            f"with seizure info. it's in the visit tab.")
