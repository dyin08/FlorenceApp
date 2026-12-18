"""Counts, durations and doses, parsed by code from Dana's own words.

Every result keeps the exact text it came from. Vague words never become numbers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_WORDNUM = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "forty-five": 45, "fortyfive": 45, "sixty": 60, "ninety": 90,
}
_NUMW = r"(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|forty-five|sixty|ninety)"


def _num(tok: str) -> float | None:
    tok = tok.strip().lower()
    if not tok:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", tok):
        return float(tok)
    if tok in _WORDNUM:
        return float(_WORDNUM[tok])
    if tok in {"a", "an"}:
        return 1.0
    if tok in {"half", "1/2", "\u00bd"}:
        return 0.5
    return None


# ---------------------------------------------------------------- durations

@dataclass
class Duration:
    text: str
    start: int
    end: int
    seconds: int | None = None       # point value, or the lower bound of a range
    max_seconds: int | None = None   # upper bound of a range
    approx: bool = False
    vague: bool = False              # words only, no value ("a while")
    bound: str | None = None         # "min" (over 5 min) or "max" (under a minute)

    @property
    def at_least(self) -> int | None:
        """The smallest length the words allow, for safety checks."""
        if self.vague:
            return None
        return self.seconds


_UNIT_S = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
           "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60, "minuts": 60, "mintues": 60,
           "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600}
_UNIT = r"(?:seconds?|secs?|sec|minutes?|minuts|mintues|mins?|min|hours?|hrs?|hr)"
_APPROX = r"(?:about|around|abt|approx(?:imately)?|roughly|like|maybe|prob(?:ably)?|~|almost|nearly|close to|just under|just over|bout)"
_MAXB = r"(?:under|less than|shorter than|below|not even|no more than|no longer than|at most|<)"
_MINB = r"(?:over|more than|longer than|at least|>)"

_DUR_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"(?:(?P<pre>{_APPROX})\s+)?(?:an?|one)\s+(?P<u>hour|hr|minute|min)\s+and\s+a\s+half", re.I), "and_half"),
    (re.compile(rf"(?:(?P<pre>{_APPROX})\s+)?(?P<n>\d+)\s+and\s+a\s+half\s+(?P<u>{_UNIT})", re.I), "n_and_half"),
    (re.compile(rf"(?:(?P<pre>{_APPROX})\s+)?half\s+(?:an?\s+)?(?P<u>hour|hr|minute|min)", re.I), "half"),
    (re.compile(rf"(?:(?P<pre>{_APPROX})\s+)?(?:an?|one)\s+(?P<u>minute|min|hour|hr|second|sec)\s+or\s+two", re.I), "one_or_two"),
    (re.compile(rf"(?:(?P<pre>{_APPROX})\s+)?(?P<a>{_NUMW})\s*(?:-|to|or|\u2013)\s*(?P<b>{_NUMW})\s*(?P<u>{_UNIT})\b", re.I), "range"),
    (re.compile(rf"(?P<n>\d+)\s*\+\s*(?P<u>{_UNIT})\b", re.I), "plus"),
    (re.compile(rf"(?:(?P<bound>{_MAXB}|{_MINB})\s+)?(?:(?P<pre>{_APPROX})\s+)?(?P<n>a\s+couple(?:\s+of)?|couple(?:\s+of)?|a\s+few|few|several)\s+(?P<u>{_UNIT})\b", re.I), "fuzzy"),
    (re.compile(rf"(?:(?P<bound>{_MAXB}|{_MINB})\s+)?(?:(?P<pre>{_APPROX})\s+)?(?P<n>{_NUMW}|an?)\s*(?:(?:full|whole|solid|good)\s+)?(?P<u>{_UNIT})\b(?P<ish>-?ish)?(?P<orso>\s+or\s+so)?", re.I), "plain"),
    (re.compile(r"(?:(?P<pre>~)\s*)?(?P<n>\d+(?:\.\d+)?)(?P<u>[smh])\b", re.I), "short_unit"),
]

_VAGUE = re.compile(
    r"\b(?:a\s+while|forever|ages|a\s+long\s+time|too\s+long|not\s+long|a\s+sec(?:ond)?|for\s+a\s+second|"
    r"a\s+bit|a\s+little\s+bit|a\s+long\s+one|so\s+long)\b",
    re.I,
)


_COUNTED = re.compile(rf"\bcounted\s+(?:to\s+)?(?P<pre>{_APPROX}\s+)?(?P<n>\d{{1,3}})\b(?!\s*(?:min|hour|hr))", re.I)
_COMPOUND = re.compile(r"\b(?P<a>\d{1,2})\s*(?:min|mins|minutes?|m)\s*,?\s*(?:and\s+)?(?P<b>\d{1,2})\s*(?:sec|secs|seconds?|s)\b", re.I)


def find_durations(text: str) -> list[Duration]:
    found: list[Duration] = []
    taken: list[tuple[int, int]] = []

    def free(s: int, e: int) -> bool:
        return all(e <= ts or s >= te for ts, te in taken)

    for m in _COUNTED.finditer(text):  # "I counted to about 60": she counted seconds
        if int(m.group("n")) <= 600:
            d = Duration(text=m.group(0).strip(), start=m.start(), end=m.end(), approx=bool(m.group("pre")))
            d.seconds = int(m.group("n"))
            found.append(d)
            taken.append(m.span())
    for m in _COMPOUND.finditer(text):  # "1 min 15 sec", "1 minute and 10 seconds"
        d = Duration(text=m.group(0).strip(), start=m.start(), end=m.end(),
                     approx=bool(re.search(rf"{_APPROX}\s*$", text[:m.start()], re.I)))
        d.seconds = int(m.group("a")) * 60 + int(m.group("b"))
        found.append(d)
        taken.append(m.span())
    for pat, kind in _DUR_PATTERNS:
        for m in pat.finditer(text):
            s, e = m.span()
            if not free(s, e):
                continue
            gd = m.groupdict()
            unit_tok = (gd.get("u") or "").lower()
            unit = _UNIT_S.get(unit_tok, _UNIT_S.get(unit_tok.rstrip("s"), None))
            if unit is None:
                continue
            approx = bool(gd.get("pre")) or bool(gd.get("ish")) or bool(gd.get("orso"))
            d = Duration(text=m.group(0).strip(), start=s, end=e, approx=approx)
            if kind == "and_half":
                d.seconds = int(unit * 1.5)
            elif kind == "n_and_half":
                d.seconds = int(unit * (float(gd["n"]) + 0.5))
            elif kind == "half":
                d.seconds = int(unit * 0.5)
            elif kind == "one_or_two":
                d.seconds, d.max_seconds = unit, unit * 2
            elif kind == "range":
                a, b = _num(gd["a"]), _num(gd["b"])
                if a is None or b is None or b <= a:
                    continue
                d.seconds, d.max_seconds = int(a * unit), int(b * unit)
            elif kind == "plus":
                d.seconds, d.bound = int(float(gd["n"]) * unit), "min"
            elif kind == "fuzzy":
                n = gd["n"].lower()
                if "couple" in n:
                    d.seconds, d.approx = 2 * unit, True
                else:
                    d.seconds, d.max_seconds, d.approx = 2 * unit, 5 * unit, True
                    d.vague = False
            elif kind in {"plain", "short_unit"}:
                n = _num(gd["n"])
                if n is None or n <= 0 or n > 600:
                    continue
                d.seconds = int(round(n * unit))
            bound = (gd.get("bound") or "").lower()
            if bound:
                d.bound = "max" if re.fullmatch(_MAXB, bound) else "min"
            if d.seconds is not None and d.seconds <= 0:
                continue
            found.append(d)
            taken.append((s, e))
    for m in _VAGUE.finditer(text):
        if free(*m.span()):
            found.append(Duration(text=m.group(0), start=m.start(), end=m.end(), vague=True))
            taken.append(m.span())
    found.sort(key=lambda d: d.start)
    return found


def parse_duration(text: str) -> Duration | None:
    ds = find_durations(text)
    return ds[0] if ds else None


# ------------------------------------------------------------------- counts

@dataclass
class Count:
    min: int | None          # None when she gave no number ("a few", "seizures")
    max: int | None
    text: str
    start: int
    end: int
    vague: bool = False
    approx: bool = False


_EVENT_NOUN = (r"(?:seizures?|siezures?|sezures?|seizurs?|sz|szs|fits?|falls?|ones?|episodes?|spells?|convulsions?|"
               r"absences?|drops?|times|meltdowns?|tantrums?|wakings?|wake\s*ups?|naps?|doses?|staring\s+spells?)")
_ADJ = r"(?:(?:really|very|pretty|super|little|short|small|tiny|quick|brief|long|big|bad|mild|minor|major|bigger|smaller|more|full|partial|absence|staring|focal|tonic|clonic|night|nighttime|day|daytime|morning|separate|different|back\s+to\s+back|more)\s+){0,3}"
_X_NOUN = r"(?:seizures?|siezures?|sezures?|seizurs?|sz|szs|fits?|falls?|episodes?|spells?|convulsions?|absences?|drops?)"
_CNUM = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
_COUNT_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"\b(?P<a>{_CNUM})\s*(?:or|-|to|\u2013|,?\s*maybe|or\s+maybe|,?\s*possibly|,?\s*prob(?:ably)?)\s*(?P<b>{_CNUM})\s+{_ADJ}{_EVENT_NOUN}\b", re.I), "range"),
    (re.compile(rf"\b(?P<w>a\s+couple(?:\s+of)?|couple(?:\s+of)?)\s+{_ADJ}{_EVENT_NOUN}\b", re.I), "couple"),
    (re.compile(rf"\b(?P<w>a\s+few|few|several|multiple|lots\s+of|a\s+lot\s+of|a\s+bunch\s+of|a\s+handful\s+of|a\s+cluster\s+of|clusters?\s+of|some|many|tons\s+of)\s+{_ADJ}{_EVENT_NOUN}\b", re.I), "vague"),
    (re.compile(rf"\b(?P<n>{_CNUM})\s+{_ADJ}{_EVENT_NOUN}\b", re.I), "num"),
    # shorthand: "seizure x3", "sz x2", "3x seizures"
    (re.compile(rf"\b{_X_NOUN}\s*x\s*(?P<n>\d{{1,2}})\b", re.I), "num"),
    (re.compile(rf"\b(?P<n>\d{{1,2}})\s*x\s+{_ADJ}{_X_NOUN}\b", re.I), "num"),
    (re.compile(r"\btwice\b", re.I), "twice"),
    (re.compile(r"\bonce\b(?!\s+(?:a|per|every)\b)", re.I), "once"),
    (re.compile(rf"\b(?:had|has|having|was|got)\s+(?P<n>{_CNUM})\b(?!\s*(?:min|sec|hour|hr|mg|ml|am|pm|:|\.|/|yrs?|years?|months?))", re.I), "had_n"),
    (re.compile(rf"\b(?P<w>another|one\s+more|1\s+more)\b", re.I), "another"),
    (re.compile(rf"\b(?P<n>{_CNUM})\s+more\b", re.I), "n_more"),
]


def parse_count(text: str) -> Count | None:
    best: Count | None = None
    for pat, kind in _COUNT_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        gd = m.groupdict()
        s, e = m.span()
        if kind == "range":
            a, b = _num(gd["a"]), _num(gd["b"])
            if a is None or b is None or b <= a or b > 50:
                continue
            c = Count(int(a), int(b), m.group(0), s, e)
        elif kind == "couple":
            c = Count(2, 2, m.group(0), s, e, approx=True)
        elif kind == "vague":
            c = Count(None, None, m.group(0), s, e, vague=True)
        elif kind in {"num", "had_n", "n_more"}:
            n = _num(gd["n"])
            if n is None or n > 50 or n != int(n):
                continue
            c = Count(int(n), int(n), m.group(0), s, e)
        elif kind == "twice":
            c = Count(2, 2, m.group(0), s, e)
        elif kind == "once":
            c = Count(1, 1, m.group(0), s, e)
        elif kind == "another":
            c = Count(1, 1, m.group(0), s, e)
        else:
            continue
        return c
    # a plural event noun with no number: at least two, words kept
    m = re.search(r"\b(?:seizures|siezures|sezures|szs|fits|falls|convulsions|absences|staring\s+spells)\b", text, re.I)
    if m and not re.search(r"\b(?:no|zero|any|without|free)\b[^.]{0,12}$", text[: m.start()], re.I):
        return Count(None, None, m.group(0), m.start(), m.end(), vague=True)
    return best


# -------------------------------------------------------------------- doses

DRUGS: dict[str, str] = {}
_DRUG_GROUPS = {
    "levetiracetam": ["levetiracetam", "keppra", "kepra", "keppera", "kep", "kepp", "spritam"],
    "clobazam": ["clobazam", "cloba", "clob", "onfi", "sympazan"],
    "valproate": ["valproate", "valproic", "depakote", "depakene", "depakon"],
    "lamotrigine": ["lamotrigine", "lamictal"],
    "oxcarbazepine": ["oxcarbazepine", "trileptal", "oxtellar"],
    "carbamazepine": ["carbamazepine", "tegretol"],
    "topiramate": ["topiramate", "topamax"],
    "zonisamide": ["zonisamide", "zonegran"],
    "ethosuximide": ["ethosuximide", "zarontin"],
    "cannabidiol": ["cannabidiol", "epidiolex", "cbd"],
    "perampanel": ["perampanel", "fycompa"],
    "brivaracetam": ["brivaracetam", "briviact"],
    "lacosamide": ["lacosamide", "vimpat"],
    "rufinamide": ["rufinamide", "banzel"],
    "cenobamate": ["cenobamate", "xcopri"],
    "fenfluramine": ["fenfluramine", "fintepla"],
    "stiripentol": ["stiripentol", "diacomit"],
    "phenobarbital": ["phenobarbital", "phenobarb", "phenobarbitol"],
    "clonazepam": ["clonazepam", "klonopin"],
    "diazepam": ["diazepam", "diastat", "valtoco"],
    "midazolam": ["midazolam", "nayzilam", "versed"],
    "melatonin": ["melatonin"],
    "risperidone": ["risperidone", "risperdal"],
    "aripiprazole": ["aripiprazole", "abilify"],
    "guanfacine": ["guanfacine", "intuniv", "tenex"],
    "clonidine": ["clonidine"],
    "methylphenidate": ["methylphenidate", "ritalin", "concerta", "methylin"],
    "sertraline": ["sertraline", "zoloft"],
}
RESCUE_KEYS = {"diazepam", "midazolam"}
for _key, _names in _DRUG_GROUPS.items():
    for _n in _names:
        DRUGS[_n] = _key
_RESCUE_WORDS = re.compile(r"\b(?:rescue(?:\s+med(?:s|icine|ication)?)?|nose\s+spray|nasal\s+spray|diastat|valtoco|nayzilam|midazolam|versed|buccal)\b", re.I)
_DRUG_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, DRUGS), key=len, reverse=True)) + r")\b", re.I)

_DOSE_UNIT = r"(?:mg|mgs|milligrams?|mcg|micrograms?|ug|g|grams?|ml|mls|milliliters?|millilitres?|cc|tabs?|tablets?|pills?|caps?|capsules?|puffs?|drops?|units?|sprays?)"
_DOSE_NUM = r"(?:\d+(?:\.\d+)?|half(?:\s+an?)?|\u00bd|1/2|one\s+and\s+a\s+half|one|two|three|four|five|ten)"
_UNIT_NORM = {"mg": "mg", "mgs": "mg", "milligram": "mg", "milligrams": "mg", "mcg": "mcg", "microgram": "mcg",
              "micrograms": "mcg", "ug": "mcg", "g": "g", "gram": "g", "grams": "g", "ml": "ml", "mls": "ml",
              "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml", "cc": "ml",
              "tab": "tab", "tabs": "tab", "tablet": "tab", "tablets": "tab", "pill": "tab", "pills": "tab",
              "cap": "cap", "caps": "cap", "capsule": "cap", "capsules": "cap", "puff": "puff", "puffs": "puff",
              "drop": "drop", "drops": "drop", "unit": "unit", "units": "unit", "spray": "spray", "sprays": "spray"}
_SLOT_WORDS = [
    ("am", r"(?:in\s+the\s+)?morning|mornings|\bam\b|a\.m\.?|breakfast|\bwake\s*up"),
    ("noon", r"\bnoon\b|lunch|midday"),
    ("pm", r"\b(?:in\s+the\s+)?evening|\bevenings|\bpm\b|p\.m\.?|dinner|supper"),
    ("bedtime", r"\b(?:at\s+)?night\b|\bnights\b|bedtime|bed\s*time|before\s+bed|at\s+bed|nighttime"),
]
_FREQ = [
    (3, r"three\s+times\s+(?:a|per)\s+day|3\s*x\s*(?:a\s+day|daily)?|\btid\b|3\s+times\s+(?:a|per)\s+day"),
    (2, r"twice\s+(?:a|per)\s+day|twice\s+daily|\bbid\b|2\s*x\s*(?:a\s+day|daily)?|2\s+times\s+(?:a|per)\s+day|two\s+times\s+(?:a|per)\s+day|\btwice\b"),
    (1, r"once\s+(?:a|per)\s+day|once\s+daily|\bdaily\b|every\s+day|\bqd\b|1\s*x\s*(?:a\s+day|daily)"),
]
_PRN = re.compile(r"\b(?:as\s+needed|prn|if\s+needed|when\s+needed)\b", re.I)
_REFUSE = [
    ("concentration", re.compile(r"\d\s*(?:mg|mcg)\s*/\s*(?:ml|cc)\b", re.I)),
    ("weight_based", re.compile(r"(?:mg|mcg)\s*/\s*kg\b", re.I)),
    ("arithmetic", re.compile(r"\b(?:doubled|double(?:d)?\s+it|halved|tripled|cut\s+it\s+in\s+half|cut\s+in\s+half|bumped\s+(?:it\s+)?up|bumped\s+(?:it\s+)?down|a\s+little\s+more|a\s+bit\s+more|a\s+bit\s+less)\b", re.I)),
    ("dose_range", re.compile(rf"\b\d+(?:\.\d+)?\s*(?:-|to)\s*\d+(?:\.\d+)?\s*{_DOSE_UNIT}\b", re.I)),
]


@dataclass
class DoseInfo:
    drug_text: str | None = None
    drug_key: str | None = None
    rescue: bool = False
    amount: float | None = None
    unit: str | None = None
    unit_assumed: bool = False
    slots: list[dict] = field(default_factory=list)   # [{"slot": "am", "amount": 250, "unit": "mg"}]
    per_day: int | None = None
    prn: bool = False
    text: str = ""
    refuse: str | None = None   # why the amount was not stored as a number


def find_drug(text: str) -> tuple[str | None, str | None, tuple[int, int] | None]:
    m = _DRUG_RE.search(text)
    if m:
        return m.group(1), DRUGS[m.group(1).lower()], m.span()
    r = _RESCUE_WORDS.search(text)
    if r:
        return r.group(0), "rescue", r.span()
    return None, None, None


def has_rescue_words(text: str) -> bool:
    return bool(_RESCUE_WORDS.search(text))


def _dose_num(tok: str) -> float | None:
    t = re.sub(r"\s+", " ", tok.strip().lower())
    if t in {"half", "half a", "half an", "\u00bd", "1/2"}:
        return 0.5
    if t == "one and a half":
        return 1.5
    return _num(t)


def parse_dose(text: str, known_unit: str | None = None) -> DoseInfo:
    info = DoseInfo(text=text)
    info.drug_text, info.drug_key, _ = find_drug(text)
    info.rescue = info.drug_key in RESCUE_KEYS or info.drug_key == "rescue"
    info.prn = bool(_PRN.search(text))
    for reason, pat in _REFUSE:
        if pat.search(text):
            info.refuse = reason
            return info

    amounts = []
    for m in re.finditer(rf"(?<![\w/:.]){_DOSE_NUM}\s*(?P<u>{_DOSE_UNIT})?\b(?!\s*(?:min|sec|hour|hr|am|pm|years?|yrs?|months?)\b)(?!\s*:)", text, re.I):
        tok = m.group(0)
        if not re.search(r"\d|half|\u00bd|one|two|three|four|five|ten", tok, re.I):
            continue
        num_part = re.sub(rf"\s*{_DOSE_UNIT}$", "", tok, flags=re.I)
        n = _dose_num(num_part)
        if n is None or n <= 0:
            continue
        # skip ages, clock times and counts of days
        after = text[m.end(): m.end() + 12].lower()
        if re.match(r"\s*(?:x|times|days?|weeks?|seizures?|sz|yo|year)", after):
            continue
        u = m.group("u")
        amounts.append({"amount": n, "unit": _UNIT_NORM.get(u.lower()) if u else None, "start": m.start(), "end": m.end()})

    slot_hits = []
    for slot, pat in _SLOT_WORDS:
        for m in re.finditer(pat, text, re.I):
            slot_hits.append((m.start(), slot))
    slot_hits.sort()

    for freq, pat in _FREQ:
        if re.search(pat, text, re.I):
            info.per_day = freq
            break

    if not amounts:
        info.refuse = "no_number"
        return info

    units = {a["unit"] for a in amounts if a["unit"]}
    if len(units) > 1:
        info.refuse = "unit_conflict"
        return info
    unit = next(iter(units)) if units else None
    if unit is None and known_unit:
        unit, info.unit_assumed = known_unit, True
    for a in amounts:
        a["unit"] = a["unit"] or unit

    if len(amounts) >= 2 and slot_hits:
        # pair each amount with the nearest slot word after it, else before it
        for a in amounts:
            after = [s for pos, s in slot_hits if pos >= a["end"]]
            before = [s for pos, s in slot_hits if pos < a["start"]]
            slot = after[0] if after else (before[-1] if before else None)
            info.slots.append({"slot": slot, "amount": a["amount"], "unit": a["unit"]})
        info.per_day = len(info.slots)
    else:
        a = amounts[0]
        info.amount, info.unit = a["amount"], a["unit"]
        slots = []
        for _, s in slot_hits:
            if s not in slots:
                slots.append(s)
        if slots:
            info.slots = [{"slot": s, "amount": a["amount"], "unit": a["unit"]} for s in slots]
            info.per_day = info.per_day or len(slots)
    if info.amount is None and info.slots:
        info.amount, info.unit = info.slots[0]["amount"], info.slots[0]["unit"]
    if info.unit is None:
        info.unit_assumed = False
    return info


def dose_phrase(d: dict | None) -> str:
    """Render a stored dose for a readback, in plain ASCII."""
    if not d:
        return ""
    def amt(x: float | None, u: str | None) -> str:
        if x is None:
            return ""
        s = ("%g" % x)
        return f"{s} {u}" if u else s
    slots = d.get("slots") or []
    if slots and len({(s["amount"], s["unit"]) for s in slots}) > 1:
        names = {"am": "morning", "noon": "noon", "pm": "evening", "bedtime": "night"}
        return ", ".join(f"{amt(s['amount'], s['unit'])} {names.get(s['slot'] or '', '')}".strip() for s in slots)
    base = amt(d.get("amount"), d.get("unit"))
    per = d.get("per_day")
    if per == 2:
        return f"{base} twice a day"
    if per == 3:
        return f"{base} three times a day"
    if per == 1:
        return f"{base} once a day"
    if slots and len(slots) == 1:
        names = {"am": "in the morning", "noon": "at noon", "pm": "in the evening", "bedtime": "at night"}
        return f"{base} {names.get(slots[0]['slot'] or '', '')}".strip()
    return base
