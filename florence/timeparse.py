"""Turn Dana's time words into a stored date, part of day and clock time.

Event times are local wall time, resolved once when the text is filed and never
recomputed. The day turns over at 04:00, so "today" sent at 12:20am means the
day that just ended. Logs look back in time; visits look forward. When the
words could mean two different days, the result asks instead of guessing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PARTS = ["early_morning", "morning", "midday", "afternoon", "evening", "night"]
PART_START = {"early_morning": 4, "morning": 6, "midday": 11, "afternoon": 13, "evening": 17, "night": 20}
PART_WORDS = {"early_morning": "early morning", "morning": "morning", "midday": "midday",
              "afternoon": "afternoon", "evening": "evening", "night": "night"}

_WD = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "weds": 2,
       "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
       "sunday": 6, "sun": 6}
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
           "sept": 9, "oct": 10, "nov": 11, "dec": 12}
_NUMWORD = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "a couple": 2, "couple": 2, "a couple of": 2, "a few": 3, "few": 3, "ten": 10, "twenty": 20,
            "thirty": 30, "fifteen": 15, "forty": 40, "forty-five": 45}


@dataclass
class TimeRef:
    date_start: date | None = None
    date_end: date | None = None
    part: str | None = None
    time_local: str | None = None
    precision: str = "undated"     # minute, approx_time, part_of_day, day, range, week, approx_date, undated
    phrase: str = ""
    spans: list[tuple[int, int]] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)
    ask: str | None = None         # day, future, old
    explicit: bool = False         # any time words were found

    def to_dict(self) -> dict:
        return {
            "date_start": self.date_start.isoformat() if self.date_start else None,
            "date_end": self.date_end.isoformat() if self.date_end else None,
            "part": self.part, "time_local": self.time_local, "precision": self.precision,
            "phrase": self.phrase, "flags": sorted(self.flags), "ask": self.ask, "explicit": self.explicit,
        }


def effective_day(anchor: datetime, tz: str, boundary: int = 4) -> tuple[date, datetime]:
    local = anchor.astimezone(ZoneInfo(tz))
    e = local.date()
    if local.hour < boundary:
        e -= timedelta(days=1)
    return e, local


def dst_flags(d: date, hh: int, mm: int, tz: str) -> set[str]:
    z = ZoneInfo(tz)
    naive = datetime(d.year, d.month, d.day, hh, mm)
    a = naive.replace(tzinfo=z, fold=0)
    rt = a.astimezone(timezone.utc).astimezone(z)
    if (rt.hour, rt.minute) != (hh, mm):
        return {"dst_gap"}
    if a.utcoffset() != naive.replace(tzinfo=z, fold=1).utcoffset():
        return {"dst_fold"}
    return set()


# --------------------------------------------------------------- patterns

_P = lambda s: re.compile(s, re.I)  # noqa: E731

_REL = _P(r"\b(?:(?P<pre>about|around|like|maybe|abt)\s+)?(?P<n>\d+|an?|one|two|three|four|five|six|ten|twenty|thirty|fifteen|forty|forty-five|a\s+couple(?:\s+of)?|a\s+few)\s+(?P<u>hours?|hrs?|hr|minutes?|mins?|min)\s+ago\b")
_JUSTNOW = _P(r"\b(?:just\s+now|just\s+happened|right\s+now|rn|happening\s+now|a\s+(?:sec|second|moment)\s+ago)\b")
_DAYBEFORE = _P(r"\b(?:the\s+)?day\s+before\s+yesterday\b")
_YEST = _P(r"\b(?:yesterday|yesterdays|yday|yest|ystrdy|ayer)\b")
_LASTNIGHT = _P(r"\blast\s+night(?:'s)?\b|\blastnight\b|\bovernight\b|\bmiddle\s+of\s+the\s+night\b")
_TONIGHT = _P(r"\b(?:tonight|tonite|2nite)\b")
_TODAY = _P(r"\b(?:today|todays|2day|tday|this\s+(?:morning|aft(?:er|r|e)?no+n|evening|am|a\.m\.|pm|p\.m\.)|earlier\s+today|earlier|hoy)\b")
_TOMORROW = _P(r"\b(?:tomorrow|tmrw|tmr|tomorow|tommorow|2morrow|ma[nñ]ana)\b")
_DAYSAGO = _P(r"\b(?P<n>\d+|two|three|four|five|six|seven|a\s+couple(?:\s+of)?|a\s+few|few)\s+days?\s+ago\b")
_WEEKAGO = _P(r"\b(?:a|one)\s+week\s+ago\b")
_LASTWEEK = _P(r"\blast\s+week\b")
_THISWEEK = _P(r"\b(?:this\s+week|all\s+week|earlier\s+this\s+week)\b")
_WEEKEND = _P(r"\b(?:over\s+the|this\s+past|past|this|last|on\s+the)\s+weekend\b")
_SINCE_WD = _P(r"\bsince\s+(?P<wd>monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|weds?|thurs?|thu|fri|sat|sun)\b")
_WD_FULL = _P(r"\b(?:(?P<mod>last|this|next|on|past)\s+)?(?P<wd>monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b")
_WD_ABBR = _P(r"\b(?:(?P<mod>last|this|next|on|past)\s+)(?P<wd>mon|tues?|weds?|thurs?|thu|fri|sat|sun)\b|\b(?P<wd2>tues|weds|thurs|fri)\b")
_DOM = _P(r"\b(?:on\s+)?the\s+(?P<d>\d{1,2})(?:st|nd|rd|th)\b")
_MD_NAME = _P(r"\b(?P<m>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ember|ober)?\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\b(?!\s*(?:min|mins|minutes|sec|secs|seconds|hours?|hrs?|mg|ml|x\b|times|seizures?))")
_MD_NUM = _P(r"\b(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{2,4}))?\b")
_UNDATED = _P(r"\b(?:(?:\d+|a|one|two|three|four|five|six|a\s+couple(?:\s+of)?|a\s+few|few|several)\s+(?:weeks?|wks?|months?|mos?)\s+(?:ago|back)|lately|these\s+days|(?:sometime\s+)?over\s+the\s+weekend|(?:sometime\s+)?(?:this\s+past|past|this|last|the)\s+weekend|between\s+(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+and\s+(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|the\s+other\s+(?:day|night|morning|afternoon|evening|week)|at\s+some\s+point\s+(?:last|this)\s+week|"
              r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+or\s+(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|yesterday\s+or\s+(?:the\s+day\s+before|today)|a\s+few\s+(?:days|nights)\s+(?:ago|back)|sometime\s+(?:last|this)\s+week|(?:last|this)\s+week\s+sometime|earlier\s+(?:this|in\s+the)\s+week|one\s+day\s+(?:last|this)\s+week|recently|a\s+while\s+(?:ago|back)|some\s+time\s+ago|a\s+few\s+weeks\s+ago|not\s+long\s+ago)\b")

_PART_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("early_morning", _P(r"\b(?:early\s+(?:this\s+)?morning|crack\s+of\s+dawn|at\s+dawn)\b")),
    ("afternoon", _P(r"\b(?:after\s+lunch|after\s+school|this\s+aft(?:er|r|e)?no+n|aft(?:er|r|e)?no+n|after\s+his\s+nap|pickup|pick\s*up)\b")),
    ("evening", _P(r"\b(?:after\s+dinner|after\s+supper|(?:before|b4)\s+dinner|dinner|dinr|dinnr|supper|evening|bath\s*time|this\s+evening)\b")),
    ("night", _P(r"\b(?:bedtime|bed\s+time|at\s+bed|before\s+bed|going\s+to\s+bed|putting\s+him\s+(?:down|to\s+bed)|"
                 r"overnight|middle\s+of\s+the\s+night|"
                 r"last\s+night|tonight|tonite|night|nite)\b")),
    ("midday", _P(r"\b(?:lunch|lunchtime|noon|midday|mid-day)\b")),
    ("morning", _P(r"\b(?:(?:before|b4)\s+school|this\s+morning|this\s+mornin|morning|mornin|breakfast|brekfast|breakfest|breakfst|bfast|brekkie|when\s+he\s+woke\s+up|first\s+thing|drop\s*off|in\s+the\s+am|this\s+am)\b")),
]

_ASLEEP_PART = _P(r"\b(?:in\s+his\s+sleep|while\s+(?:he\s+was\s+)?(?:asleep|sleeping)|asleep)\b")
_CLOCK = _P(r"(?:\b(?P<pre>at|around|about|abt|by|@|~|like)\s*)?(?<![\d:/.])(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?|am|pm|a|p)?(?P<ish>ish)?\b(?!\s*(?:min|mins|minutes|sec|secs|seconds|hours?|hrs?|mg|ml|days?|weeks?|wks?|months?|mos?\b|years?|yrs?|y/?o\b|times|x\b|seizures?|sz|/|\d))")


def _clock_matches(text: str) -> list[re.Match]:
    out = []
    for m in _CLOCK.finditer(text):
        h = int(m.group("h"))
        if h > 23:
            continue
        if not (m.group("pre") or m.group("m") or m.group("ap") or m.group("ish")):
            continue
        if m.group("ap") in {"a", "p"} and not m.group("m"):
            # "at 3 a" is unusual; require the full form when bare
            pass
        if m.group("pre") and m.group("pre").lower() in {"about", "abt", "like", "~"} and not (m.group("m") or m.group("ap") or m.group("ish")):
            continue  # "about 2" is a count or length, not a clock time
        out.append(m)
    return out


def _past_weekday(e: date, wd: int, include_today: bool = True) -> date:
    delta = (e.weekday() - wd) % 7
    if delta == 0 and not include_today:
        delta = 7
    return e - timedelta(days=delta)


def _next_weekday(e: date, wd: int, include_today: bool = True) -> date:
    delta = (wd - e.weekday()) % 7
    if delta == 0 and not include_today:
        delta = 7
    return e + timedelta(days=delta)


def _n(tok: str) -> int | None:
    tok = re.sub(r"\s+", " ", tok.strip().lower())
    if tok.isdigit():
        return int(tok)
    return _NUMWORD.get(tok)


def resolve(text: str, anchor: datetime, tz: str, mode: str = "log", boundary: int = 4,
            default: str | None = "today") -> TimeRef:
    """Resolve time words in `text` against the message time `anchor`.

    mode "log" reads dates backward from today; mode "appt" reads them forward.
    default: "today", "last_night", "tonight" or None (undated) when no words are found.
    """
    e, local = effective_day(anchor, tz, boundary)
    t = text or ""
    ref = TimeRef()

    def mark(m: re.Match):
        ref.spans.append(m.span())
        ref.phrase = (ref.phrase + " " + m.group(0).strip()).strip()
        ref.explicit = True

    # ---- relative times: computed on the absolute clock, so DST is handled
    m = _REL.search(t)
    if m:
        n = _n(m.group("n")) or 1
        unit = 3600 if m.group("u").lower().startswith("h") else 60
        if n * unit > 14 * 86400:
            ref.ask = "day"  # "99999 minutes ago" is not a time to file
        else:
            inst = anchor.astimezone(timezone.utc) - timedelta(seconds=n * unit)
            loc = inst.astimezone(ZoneInfo(tz))
            mark(m)
            ref.date_start = ref.date_end = loc.date()
            ref.time_local = f"{loc.hour:02d}:{loc.minute:02d}"
            ref.part = _part_of_hour(loc.hour)
            ref.precision = "approx_time"
            return ref
    m = _JUSTNOW.search(t)
    other_part = next((pt for pt, pat in _PART_PATTERNS if pat.search(t)), None)
    if m and other_part and other_part != _part_of_hour(local.hour):
        m = None  # "rn at dinner" sent at 9pm: the meal word dates it, "rn" is texting noise
    if m:
        mark(m)
        ref.date_start = ref.date_end = local.date()
        ref.time_local = f"{local.hour:02d}:{local.minute:02d}"
        ref.part = _part_of_hour(local.hour)
        ref.precision = "approx_time"
        return ref

    day: date | None = None
    rng: tuple[date, date] | None = None
    implied_part: str | None = None

    if (m := _UNDATED.search(t)):
        mark(m)
        ref.precision = "undated"
        ref.ask = "day"
    elif (m := _DAYBEFORE.search(t)):
        mark(m); day = e - timedelta(days=2)
    elif (m := _LASTNIGHT.search(t)):
        mark(m); day = e - timedelta(days=1); implied_part = "night"
        if m.group(0).lower().startswith("overnight") or "middle" in m.group(0).lower():
            day = e - timedelta(days=1) if local.hour < 18 else e
    elif (m := _YEST.search(t)):
        mark(m); day = e - timedelta(days=1)
    elif (m := _TONIGHT.search(t)):
        mark(m); day = e; implied_part = "night"
    elif (m := _TOMORROW.search(t)):
        mark(m); day = e + timedelta(days=1)
    elif (m := _TODAY.search(t)):
        mark(m); day = e
    elif (m := _DAYSAGO.search(t)):
        mark(m)
        n = _n(m.group("n")) or 2
        if n > 3650:
            ref.ask = "day"  # not a real date; asking beats an overflow
        else:
            day = e - timedelta(days=n)
        if "couple" in m.group("n").lower() or "few" in m.group("n").lower():
            ref.flags.add("approx_date")
    elif (m := _WEEKAGO.search(t)):
        mark(m); day = e - timedelta(days=7); ref.flags.add("approx_date")
    elif (m := _SINCE_WD.search(t)):
        mark(m)
        start = _past_weekday(e, _WD[m.group("wd").lower()], include_today=False)
        rng = (start, e)
    elif (m := _LASTWEEK.search(t)):
        mark(m)
        this_monday = e - timedelta(days=e.weekday())
        rng = (this_monday - timedelta(days=7), this_monday - timedelta(days=1))
        ref.precision = "week"
    elif (m := _THISWEEK.search(t)):
        mark(m)
        rng = (e - timedelta(days=e.weekday()), e)
    elif (m := _WEEKEND.search(t)):
        mark(m)
        sat = _past_weekday(e, 5, include_today=True)
        if "last" in m.group(0).lower() and e.weekday() >= 5:
            sat -= timedelta(days=7)
        rng = (sat, min(sat + timedelta(days=1), e))
    elif (m := _WD_FULL.search(t)) or (m := _WD_ABBR.search(t)):
        mark(m)
        wd_tok = (m.groupdict().get("wd") or m.groupdict().get("wd2") or "").lower()
        wd = _WD[wd_tok]
        mod = (m.groupdict().get("mod") or "").lower()
        if mode == "appt":
            day = _next_weekday(e, wd, include_today=(mod != "next"))
            if mod == "next" and (day - e).days <= 6:
                ref.flags.add("next_ambiguous")
        else:
            day = _past_weekday(e, wd, include_today=(mod not in {"last", "past"}))
    elif (m := _MD_NAME.search(t)) or (m := _MD_NUM.search(t)):
        mark(m)
        mo = m.group("m").lower()
        month = _MONTHS.get(mo[:4] if mo.startswith("sept") else mo[:3]) if not mo.isdigit() else int(mo)
        d = int(m.group("d"))
        year = e.year
        if m.groupdict().get("y"):
            y = int(m.group("y")); year = y + 2000 if y < 100 else y
        try:
            cand = date(year, month, d)
            if not m.groupdict().get("y"):
                if mode == "log" and cand > e:
                    cand = date(year - 1, month, d)
                elif mode == "appt" and cand < e:
                    cand = date(year + 1, month, d)
            day = cand
        except (ValueError, TypeError):
            ref.ask = "day"
    elif (m := _DOM.search(t)):
        mark(m)
        d = int(m.group("d"))
        cand = None
        y, mo = e.year, e.month
        for _ in range(2):  # this month or last; further back, ask
            try:
                c = date(y, mo, d)
                if (mode == "log" and c <= e) or (mode == "appt" and c >= e):
                    cand = c
                    break
            except ValueError:
                pass
            if mode == "log":
                mo -= 1
                if mo == 0:
                    mo, y = 12, y - 1
            else:
                mo += 1
                if mo == 13:
                    mo, y = 1, y + 1
        if cand:
            day = cand
        else:
            ref.ask = "day"

    # ---- part of day
    part = None
    for p, pat in _PART_PATTERNS:
        pm = pat.search(t)
        if pm and not any(s <= pm.start() < e2 for s, e2 in ref.spans if p == implied_part):
            part = p
            if pm.span() not in ref.spans:
                ref.spans.append(pm.span())
                if pm.group(0).lower() not in ref.phrase.lower():
                    ref.phrase = (ref.phrase + " " + pm.group(0).strip()).strip()
            ref.explicit = True
            break
    if part is None and _ASLEEP_PART.search(t) and not re.search(r"\d", t):
        part = "night"  # "in his sleep" says night only when nothing else says when
        ref.explicit = True
    part = part or implied_part

    # ---- clock time
    clock = None
    cms = _clock_matches(t)
    if cms:
        cm = cms[0]
        h = int(cm.group("h")); mi = int(cm.group("m") or 0)
        ap = (cm.group("ap") or "").lower().replace(".", "")
        if mi > 59:
            cms = []
        else:
            mark(cm)
            approx = bool(cm.group("ish")) or (cm.group("pre") or "").lower() in {"around", "about", "abt", "~", "like", "by"}
            if ap.startswith("p") and h < 12:
                h += 12
            elif ap.startswith("a") and h == 12:
                h = 0
            elif not ap and h <= 12 and 5 <= h < 12 and _TONIGHT.search(t):
                h += 12  # "at 5:40 tonight" is 5:40 pm
            elif not ap and h <= 12:
                h = _pick_ampm(h, part, day, e, local)
            clock = (h, mi, approx)

    # ---- assemble
    if ref.ask == "day" and day is None and rng is None:
        ref.part = part
        ref.precision = "undated"
        return ref

    if rng:
        ref.date_start, ref.date_end = rng
        ref.precision = ref.precision if ref.precision == "week" else "range"
        ref.part = None
    elif day is not None or clock or part:
        if day is None:
            if clock:
                # most recent past occurrence of the clock time
                h, mi, _ = clock
                cand = datetime(local.year, local.month, local.day, h, mi)
                day = local.date() if (h, mi) <= (local.hour, local.minute) else local.date() - timedelta(days=1)
                if mode == "appt" and (h, mi) > (local.hour, local.minute):
                    day = local.date()
            else:
                day = e
        if clock and implied_part == "night" and clock[0] < 6:
            day = day + timedelta(days=1)  # "1:30 last night" is after midnight
        ref.date_start = ref.date_end = day
        if clock:
            h, mi, approx = clock
            ref.time_local = f"{h:02d}:{mi:02d}"
            ref.part = _part_of_hour(h)  # "at 7 tonight" is evening: the clock is finer than the word
            if h < boundary and ref.part in {"morning", "early_morning"}:
                ref.part = "night"  # "2:30 this morning" is the middle of the night
            ref.precision = "approx_time" if approx else "minute"
            ref.flags |= dst_flags(day, h, mi, tz)
        elif part:
            ref.part = part
            ref.precision = "part_of_day"
        else:
            ref.precision = "approx_date" if "approx_date" in ref.flags else "day"
    else:
        # nothing said about time
        ref.explicit = False
        if default == "today":
            ref.date_start = ref.date_end = e
            ref.precision = "day"
        elif default == "last_night":
            ref.date_start = ref.date_end = e - timedelta(days=1)
            ref.part = "night"
            ref.precision = "part_of_day"
        elif default == "tonight":
            ref.date_start = ref.date_end = e
            ref.part = "night"
            ref.precision = "part_of_day"
        else:
            ref.precision = "undated"
        return ref

    if local.hour < boundary and ref.date_start == e and day is not None and _TODAY.search(t):
        ref.flags.add("day_boundary")

    # ---- checks
    if mode == "log" and ref.date_start is not None:
        if ref.date_start > e:
            ref.ask = "future"
        elif ref.date_start == e and ref.time_local:
            hh, mm = map(int, ref.time_local.split(":"))
            ev = datetime(e.year, e.month, e.day, hh, mm, tzinfo=ZoneInfo(tz))
            if ev > local + timedelta(minutes=20) and ev.date() == local.date():
                ref.ask = "future"
        elif (ref.date_start == e and ref.part and local.hour >= boundary and local.date() == e
              and PART_START[ref.part] > local.hour + 1 and ref.part != "night"):
            ref.ask = "future"
        if ref.date_start < e - timedelta(days=60):
            ref.ask = "old"
    return ref


def _part_of_hour(h: int) -> str:
    if 4 <= h < 6:
        return "early_morning"
    if 6 <= h < 11:
        return "morning"
    if 11 <= h < 13:
        return "midday"
    if 13 <= h < 17:
        return "afternoon"
    if 17 <= h < 20:
        return "evening"
    return "night"


def _pick_ampm(h: int, part: str | None, day: date | None, e: date, local: datetime) -> int:
    if h == 12:
        return 12
    if part in {"early_morning", "morning"}:
        return h % 12
    if part in {"midday"}:
        return h if h >= 11 else h + 12
    if part in {"afternoon", "evening"}:
        return h + 12 if h < 12 else h
    if part == "night":
        return h + 12 if h >= 6 else h  # "at 2 in the night" stays 2am
    if day is not None and day != local.date():
        return h if 7 <= h <= 11 else h + 12
    # same day, no part: the most recent past occurrence
    am, pm = h % 12, h % 12 + 12
    now_h = local.hour + local.minute / 60
    if pm <= now_h:
        return pm
    if am <= now_h:
        return am
    return pm  # both future today: the evening before, date handled by caller


def describe_day(d: date | None, e: date) -> str:
    """'today, mon nov 23' / 'yesterday, sun nov 22' / 'fri nov 20'."""
    if d is None:
        return "no date"
    base = d.strftime("%a %b ").lower() + str(d.day)
    if d == e:
        return f"today, {base}"
    if d == e - timedelta(days=1):
        return f"yesterday, {base}"
    return base
