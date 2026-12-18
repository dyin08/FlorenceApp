"""The doctor's one-pager. Every figure is computed from current revisions in one
read, with one cutoff, when the page opens."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import record
from .db import parse_iso, unj
from .quantities import dose_phrase
from .reply import ascii_fold, when_of
from .timeparse import effective_day

WINDOW_DAYS = 28
MAX_SIDE = 14
MIN_SIDE = 7
MIN_COVERAGE = 0.7
FIRST_SHEET_SEIZURES = 8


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

    glance = [
        {"label": "Seizures reported", "value": tally_text(tot), "src": [s for e in positives for s in src(e)]},
        {"label": "Longest", "value": f"\"{longest['text']}\" ({longest['date']})" if longest else "not every length was given",
         "src": longest["src"] if longest else []},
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
            sides.append({"label": f"{n} days {label} ({fmt_range(x0, x1)})", "count": tally_text(tally(seizures, x0, x1)),
                          "info": f"info on {info} of {n} days", "coverage": info / n})
        comp["sides"] = sides
        comp["note"] = (f"{fmt_day(cd)} is in neither. Days without info are not counted as zero."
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
        seizure_rows.append({"date": fmt_range(d0, d1), "time": t or "not given",
                             "length": f"\"{ascii_fold(e['duration_text'])}\"" if e.get("duration_text") else "not given",
                             "said": ascii_fold(e.get("words") or ""), "notes": notes, "src": src(e)})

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
        items = [{"date": fmt_day(_d(e["date_start"])) + (", corrected" if e["entry_id"] in corrected_ids else ""),
                  "said": ascii_fold(e.get("words") or ""), "src": src(e)} for e in es[:4]]
        other.append({"label": label, "n": len(es), "quotes": items, "more": max(0, len(es) - 4)})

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
