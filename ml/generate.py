"""Synthetic training data for the clause reader.

Composes turns of 1 to 3 messages from labeled fragments (event cores plus
time, duration, count, description and reaction fragments), joins them with
varied joiners, adds texting noise, then cuts each message with the real
`split_clauses` and labels every clause from the fragment it overlaps most
(an event core beats a detail fragment).

    .venv/bin/python -m ml.generate --turns 13000 --seed 7 --out ml/.work/data.jsonl

Each output row: {"clause", "turn", "kind", "status", "intent", "tid"}.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from florence.clauses import split_clauses  # noqa: E402
from florence.textutil import clean_text  # noqa: E402
from ml import banks  # noqa: E402
from ml.banks import CORES, DETAIL, INTENTS, SLOTS  # noqa: E402

KINDS = ["seizure", "fall", "sleep", "food", "mood_behavior", "illness", "dose_event", "med_statement",
         "doctor_question", "note", "none"]
STATUSES = ["happened", "did_not_happen", "unsure", "hypothetical", "not_about_child", "old_history"]
INTENT_LABELS = ["log", "correct", "remove", "undo", "recall", "onepager", "advice", "chat"]

KIND_W = {"seizure": .26, "fall": .08, "sleep": .11, "food": .08, "mood_behavior": .10, "illness": .09,
          "dose_event": .10, "med_statement": .08, "doctor_question": .045, "note": .055}
STATUS_W = {"happened": .56, "did_not_happen": .10, "unsure": .07, "hypothetical": .10, "not_about_child": .10,
            "old_history": .07}
SINGLE_INTENT_W = {"correct": .22, "remove": .16, "undo": .09, "recall": .15, "onepager": .09, "advice": .17,
                   "chat": .12}

EMOJI = ["😩", "😭", "🙏", "😢", "🙄", "😅", "😬", "❤️", "👍", "🎉", "🙌", "😡", "😴", "🤒", "💊", "😔", "🤞", "😞",
         "🥲", "💙", "😤", "🫠", "😮‍💨"]

_PAREN = re.compile(r"\(([^()]*)\)")
_SLOT = re.compile(r"\{(\w+)\}")


def expand(t: str, rng: random.Random, extra: dict | None = None) -> str:
    def slot(m):
        name = m.group(1)
        if extra and name in extra:
            v = extra[name]
            return v if isinstance(v, str) else expand(rng.choice(v), rng, extra)
        return expand(rng.choice(SLOTS[name]), rng, extra)

    t = _SLOT.sub(slot, t)
    while True:
        m = _PAREN.search(t)
        if not m:
            break
        t = t[:m.start()] + rng.choice(m.group(1).split("|")) + t[m.end():]
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- noise
SHORT = [
    (r"\babout\b", ["abt", "bout", "abt"]), (r"\bwith\b", ["w/", "w"]), (r"\bbefore\b", ["b4", "bfore"]),
    (r"\btoday\b", ["2day", "tday"]), (r"\btonight\b", ["2nite", "tonite"]), (r"\btomorrow\b", ["tmrw", "tmr", "tomorow"]),
    (r"\bbecause\b", ["bc", "cuz"]), (r"\byou\b", ["u"]), (r"\byour\b", ["ur"]), (r"\bare\b", ["r"]),
    (r"\bminutes\b", ["mins", "min"]), (r"\bminute\b", ["min"]), (r"\bseconds\b", ["secs", "sec"]),
    (r"\bhours\b", ["hrs", "hr"]), (r"\bplease\b", ["pls", "plz"]), (r"\bright now\b", ["rn"]),
    (r"\bthis morning\b", ["this am", "this morn"]), (r"\bnight\b", ["nite"]), (r"\bthrough\b", ["thru"]),
    (r"\bthough\b", ["tho"]), (r"\breally\b", ["rly", "realy"]), (r"\bprobably\b", ["prob", "prolly"]),
    (r"\bsomething\b", ["smth", "sumthin"]), (r"\bthanks\b", ["thx", "tks"]), (r"\bgoing to\b", ["gonna"]),
    (r"\bseizures\b", ["szs", "sz"]), (r"\bseizure\b", ["sz"]), (r"\bmedicine\b", ["meds"]),
    (r"\bdoctor\b", ["dr", "doc"]), (r"\bappointment\b", ["appt"]), (r"\bwhat\b", ["wat", "wht"]),
    (r"\bdon't\b", ["dont", "dnt"]), (r"\bsleep\b", ["slp"]),
]
APOS = re.compile(r"\b(\w+)'(s|t|m|ll|re|d|ve)\b")
DICTATION = [(r"\btwo\b", "to"), (r"\btwo\b", "too"), (r"\basleep\b", "a sleep"), (r"\bseizures\b", "seizure's"),
             (r"\bseizure\b", "seizer"), (r"\bhe'd\b", "heed"), (r"\bfour\b", "for"), (r"\bone\b", "won"),
             (r"\bkeppra\b", "kept ra"), (r"\bnap\b", "nab"), (r"\bfever\b", "fever"), (r"\bhis\b", "is")]
KEEP = {"no", "not", "never", "didn't", "didnt", "without", "zero", "free", "if", "maybe", "might", "think", "sure",
        "worried", "hope", "scared", "used", "first", "ago", "wasn't", "none", "nothing", "any", "hasn't", "haven't",
        "won't", "can't", "cant", "undo", "delete", "remove", "sister", "brother", "cousin", "nephew", "niece",
        "daughter", "friend's", "husband", "mom", "baby", "toddler", "little", "when", "possibly", "unsure",
        "could", "probably", "plan", "wants", "next", "tomorrow", "tonight", "actually", "meant", "wrong", "fell",
        "asleep", "fit", "summary", "pager", "should", "normal", "ask", "question", "questions", "how", "many"}
KEYS = "qwertyuiopasdfghjklzxcvbnm"
NEAR = {c: (KEYS[max(0, i - 1)] + KEYS[min(len(KEYS) - 1, i + 1)]) for i, c in enumerate(KEYS)}


def typo(text: str, rng: random.Random) -> str:
    words = list(re.finditer(r"[A-Za-z']{4,}", text))
    words = [w for w in words if w.group(0).lower() not in KEEP]
    if not words:
        return text
    w = rng.choice(words)
    s = w.group(0)
    i = rng.randrange(1, len(s) - 1)
    op = rng.random()
    if op < .3:
        s2 = s[:i] + s[i + 1] + s[i] + s[i + 2:]
    elif op < .55:
        s2 = s[:i] + s[i + 1:]
    elif op < .75:
        s2 = s[:i] + s[i] + s[i:]
    else:
        c = s[i].lower()
        s2 = s[:i] + (rng.choice(NEAR[c]) if c in NEAR else c) + s[i + 1:]
    return text[:w.start()] + s2 + text[w.end():]


def noisy(text: str, rng: random.Random, level: float) -> str:
    if rng.random() < .35 * level:
        for pat, subs in SHORT:
            if rng.random() < .5 and re.search(pat, text, re.I):
                text = re.sub(pat, rng.choice(subs), text, count=1, flags=re.I)
    if rng.random() < .4:
        text = APOS.sub(lambda m: m.group(1) + m.group(2), text)
    if rng.random() < .09 * level:
        text = typo(text, rng)
    if rng.random() < .05 * level:
        pat, sub = rng.choice(DICTATION)
        text = re.sub(pat, sub, text, count=1, flags=re.I)
    if rng.random() < .06:
        text = text + rng.choice(["", " "]) + rng.choice(EMOJI) * rng.choice([1, 1, 1, 2])
    return text


# ---------------------------------------------------------------- fragments
class Frag:
    __slots__ = ("text", "kind", "status", "intent", "core", "sz")

    def __init__(self, text, kind="none", status="happened", intent="log", core=False, sz=False):
        self.text, self.kind, self.status, self.intent, self.core, self.sz = text, kind, status, intent, core, sz


def atomic(text: str) -> bool:
    cs = split_clauses(text)
    return len(cs) == 1 and cs[0].text == text.strip()


def sample_text(templates, rng, extra=None, tries=30, level=1.0):
    for _ in range(tries):
        t = noisy(expand(rng.choice(templates), rng, extra), rng, level)
        t = clean_text(t)
        if t and atomic(t):
            return t
    return None


def wchoice(rng, weights: dict):
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


SZ_WORD = re.compile(r"seiz|sz|siez|sez|fit|convuls|absence|staring spell|tonic|clonic|gtc|grand mal|spasm|myoclon|cluster", re.I)


def core_frag(kind, status, rng, level):
    text = sample_text(CORES[kind][status], rng, level=level)
    if text is None:
        return None
    return Frag(text, kind, status, "log", True, sz=(kind == "seizure" and bool(SZ_WORD.search(text))))


def detail(kind_name, rng, level):
    text = sample_text(DETAIL[kind_name], rng, level=level)
    return Frag(text) if text else None


def make_unit(kind, status, rng, level, has_sz):
    """Return a list of (frag, joiner_before) for one event, details included."""
    core = core_frag(kind, status, rng, level)
    if core is None:
        return []
    before, after = [], []
    if kind == "seizure" and status == "happened":
        if rng.random() < .12:
            before.append(detail("reporter", rng, level))
        for name, p in (("time", .35), ("dur", .4), ("count", .1), ("desc", .35), ("react", .15)):
            if rng.random() < p:
                (before if name == "time" and rng.random() < .2 else after).append(detail(name, rng, level))
    if rng.random() < .08:  # an opener with no fact of its own: "rough morning, ...", "update, ..."
        before.insert(0, detail("react", rng, level))
    if kind == "seizure" and status == "happened":  # "... then slept 2 hrs"
        if rng.random() < .12:
            sl = sample_text(["slept {hrs}", "slept (after|the rest of the day|for a while|it off)", "slept {hrs} after",
                              "napped {hrs}", "slept", "he slept after", "crashed for {hrs}", "slept til {clock}"], rng, level=level)
            if sl:
                after.append(Frag(sl, "sleep", "happened", "log", True))
    elif kind == "seizure" and status in ("unsure",):
        if rng.random() < .3:
            after.append(detail("not_sure", rng, level))
        if rng.random() < .3:
            after.append(detail(rng.choice(["time", "dur", "desc"]), rng, level))
    elif kind == "fall" and status == "happened":
        for name, p in (("time", .3), ("fall_desc", .35), ("react", .1)):
            if rng.random() < p:
                after.append(detail(name, rng, level))
        if rng.random() < .25:
            t = sample_text(banks.FALL_FOLLOW, rng, level=level)
            if t:
                after.insert(0, Frag(t, "fall", "happened", "log", True))
    elif status == "happened":
        if kind in ("med_statement", "sleep", "dose_event") and rng.random() < {"med_statement": .3, "sleep": .15,
                                                                               "dose_event": .1}[kind]:
            t = detail("tail", rng, level)
            if t:
                t.status = "tail"
                after.append(t)
        for name, p in (("time", .2), ("react", .08)):
            if rng.random() < p:
                after.append(detail(name, rng, level))
    else:
        if rng.random() < .12:
            after.append(detail(rng.choice(["time", "react"]), rng, level))
    seq = [f for f in before if f] + [core] + [f for f in after if f]
    out = []
    for i, f in enumerate(seq):
        if i == 0:
            out.append((f, None))
        elif f.status == "tail":
            f.status = "happened"
            out.append((f, rng.choice([" and ", " and ", " & ", ", "])))
        elif not f.core:
            out.append((f, rng.choices([" ", ", ", ". ", " - ", "... ", "\n", "! ", " and "],
                                       weights=[40, 36, 6, 4, 5, 4, 2, 3])[0]))
        else:
            out.append((f, rng.choices([", ", " then ", " and ", ". ", " "], weights=[35, 20, 20, 15, 10])[0]))
    return out


UNIT_JOIN = ([", ", ". ", " and ", " ", "\n", " then ", " but ", "! ", "... ", " - ", " + ", " & ", " also ", " plus ",
              "; ", "!! ", ".. "],
             [30, 18, 12, 4, 7, 4, 4, 4, 5, 3, 1, 1, 1, 1, 1, 2, 2])


def log_units(rng, level, n_units):
    units, has_sz = [], False
    for _ in range(n_units):
        if has_sz and rng.random() < .22:
            t = sample_text(banks.SZ_FOLLOW, rng, level=level)
            if t:
                u = [(Frag(t, "seizure", "happened", "log", True), None)]
                for name, p in (("dur", .3), ("desc", .15)):
                    if rng.random() < p:
                        d = detail(name, rng, level)
                        if d:
                            u.append((d, rng.choice([" ", ", ", ", "])))
                units.append(u)
                continue
        kind = wchoice(rng, KIND_W)
        avail = {s: w for s, w in STATUS_W.items() if s in CORES[kind]}
        status = wchoice(rng, avail)
        u = make_unit(kind, status, rng, level, has_sz)
        if u:
            units.append(u)
            has_sz = has_sz or any(f.sz and f.status == "happened" for f, _ in u)
    return units


def intent_frags(intent, rng, level):
    """One non-log message as a fragment list."""
    if intent == "correct":
        r = rng.random()
        if r < .45:
            new = rng.choice(list(banks.CORRECT_KIND))
            old_k = rng.choice([k for k in banks.CORRECT_KIND if k != new])
            extra = {"new": rng.choice(banks.CORRECT_KIND[new]), "old": rng.choice(banks.CORRECT_KIND[old_k])}
            t = sample_text(banks.CORRECT_KIND_T, rng, extra, level=level * .7)
            return [(Frag(t, new, "happened", "correct", True), None)] if t else []
        if r < .6:
            a, b, new = rng.choice(banks.CORRECT_SPLIT)
            old_k = rng.choice([k for k in banks.CORRECT_KIND if k != new])
            extra = {"old": rng.choice(banks.CORRECT_KIND[old_k]), "sznew": ["seizure", "absence", "sz", "staring spell"]}
            ta, tb = sample_text([a], rng, extra, level=level * .7), sample_text([b], rng, extra, level=level * .7)
            if not ta or not tb:
                return []
            return [(Frag(ta, "none", "happened", "correct", False), None),
                    (Frag(tb, new, "happened", "correct", True), rng.choice([", ", " ", ". ", " - ", "! "]))]
        extra = {"n": SLOTS["num"], "m": SLOTS["num"]}
        if r < .75:
            a, b = rng.choice(banks.CORRECT_VALUE_SPLIT)
            ta, tb = sample_text([a], rng, extra, level=level * .7), sample_text([b], rng, extra, level=level * .7)
            if not ta or not tb:
                return []
            return [(Frag(ta, intent="correct"), None),
                    (Frag(tb, intent="correct"), rng.choice([", ", ". ", " - ", "! "]))]
        t = sample_text(banks.CORRECT_VALUE, rng, extra, level=level * .7)
        return [(Frag(t, intent="correct"), None)] if t else []
    t = sample_text(INTENTS[intent], rng, level=level * .7)
    return [(Frag(t, intent=intent), None)] if t else []


def end_punct(rng, intent):
    if intent in ("recall", "advice", "onepager"):
        return rng.choices(["?", "", "??", " ?", "!"], weights=[45, 45, 5, 2, 3])[0]
    if intent == "chat":
        return rng.choices(["", "!", "!!", ".", " " + rng.choice(EMOJI)], weights=[50, 25, 8, 7, 10])[0]
    return rng.choices(["", ".", "!", "!!", "...", " " + rng.choice(EMOJI), "?"], weights=[55, 15, 8, 3, 3, 8, 0.5])[0]


def make_turn(rng):
    level = rng.choice([0.3, 1.0, 1.0, 1.6])
    r = rng.random()
    msgs = []  # list of lists of (frag, joiner)
    if r < .52:
        n_units = rng.choices([1, 2, 3, 4], weights=[30, 35, 22, 13])[0]
        units = log_units(rng, level, n_units)
        if not units:
            return None
        seq = []
        for u in units:
            for k, (f, j) in enumerate(u):
                if k == 0 and seq:
                    j = rng.choices(*UNIT_JOIN)[0]
                seq.append([f, j, k == 0])
        n_msgs = rng.choices([1, 2, 3], weights=[62, 27, 11])[0]
        breaks = [i for i in range(1, len(seq))]
        wts = [4 if seq[i][2] else 1 for i in breaks]
        cut = set()
        for _ in range(min(n_msgs - 1, len(breaks))):
            i = rng.choices(breaks, weights=wts)[0]
            cut.add(i)
        cur = []
        for i, (f, j, _) in enumerate(seq):
            if i in cut:
                msgs.append(cur)
                cur = []
                j = None
            cur.append((f, j))
        msgs.append(cur)
        msgs = [(m, "log") for m in msgs]
    elif r < .87:
        intent = wchoice(rng, SINGLE_INTENT_W)
        m = intent_frags(intent, rng, level)
        if not m:
            return None
        if intent != "chat" and rng.random() < .15:
            c = sample_text(["thanks", "ok", "ok thanks", "hi", "hey", "sorry", "ugh", "thank you", "ok cool", "great"], rng)
            if c:
                if rng.random() < .5:
                    m = [(Frag(c, intent="chat"), None), (m[0][0], rng.choice(["! ", ". ", ", ", " "]))] + m[1:]
                else:
                    msgs.append(([(Frag(c, intent="chat"), None)], "chat"))
        msgs.insert(0, (m, intent))
        if rng.random() < .08:
            msgs.reverse()
    else:
        n_units = rng.choices([1, 2, 3], weights=[45, 40, 15])[0]
        units = log_units(rng, level, n_units)
        if not units:
            return None
        seq = []
        for u in units:
            for k, (f, j) in enumerate(u):
                if k == 0 and seq:
                    j = rng.choices(*UNIT_JOIN)[0]
                seq.append((f, j))
        other = rng.choices(["advice", "recall", "chat", "onepager", "correct"], weights=[40, 15, 30, 8, 7])[0]
        om = intent_frags(other, rng, level)
        if not om:
            return None
        if other == "chat" and rng.random() < .35:
            msgs = [(om, "chat"), (seq, "log")]
        else:
            msgs = [(seq, "log"), (om, other)]

    texts, spans = [], []
    for frs, intent in msgs:
        s, sp = "", []
        for f, j in frs:
            if j is not None and s:
                if j == ". " and rng.random() < .03:
                    j = " period "
                elif j == ", " and rng.random() < .01:
                    j = " comma "
                s += j
            sp.append((len(s), len(s) + len(f.text), f))
            s += f.text
        s += end_punct(rng, intent)
        cr = rng.random()
        if cr < .55:
            s2 = s.lower()
        elif cr < .88:
            s2 = s[:1].upper() + s[1:]
        elif cr < .93:
            s2 = s.upper()
        else:
            s2 = s
        if len(s2) == len(s):
            s = s2
        if clean_text(s) != s:
            return None
        texts.append(s)
        spans.append(sp)

    turn = " ".join(texts)
    rows = []
    for s, sp in zip(texts, spans):
        for c in split_clauses(s):
            best, best_key = None, None
            for a, b, f in sp:
                ov = min(b, c.end) - max(a, c.start)
                if ov <= 0:
                    continue
                key = (f.core, ov)
                if best_key is None or key > best_key:
                    best, best_key = f, key
            if best is None:
                last = sp[-1][2]
                best = Frag("", intent=last.intent)
            if not re.search(r"[A-Za-z0-9\u00c0-\u024f]", c.text):
                kind, status = "none", "happened"
            else:
                kind, status = best.kind, best.status
            if best.intent != "log" and not (best.intent == "correct"):
                kind, status = "none", "happened"
            if kind == "none":
                status = "happened"
            rows.append({"clause": c.text, "turn": turn, "kind": kind, "status": status, "intent": best.intent})
    return rows


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", type=int, default=13000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(ROOT / "ml/.work/data.jsonl"))
    args = ap.parse_args()
    rng = random.Random(args.seed)

    # Decontamination only: drop generated turns that reproduce a held-out clause
    # of 4+ words or a held-out turn. The generator never reads labels from these.
    held = set()
    for name in ("reader_dev", "reader_test"):
        p = ROOT / "evals" / f"{name}.jsonl"
        if p.exists():
            for line in open(p):
                r = json.loads(line)
                held.add(norm(r["turn"]))
                if len(norm(r["clause"]).split()) >= 4:
                    held.add(norm(r["clause"]))

    out, seen, dropped, tid = [], set(), 0, 0
    while tid < args.turns:
        rows = make_turn(rng)
        if not rows:
            continue
        if any(norm(r["clause"]) in held for r in rows) or norm(rows[0]["turn"]) in held:
            dropped += 1
            continue
        key = rows[0]["turn"]
        if key in seen:
            continue
        seen.add(key)
        for r in rows:
            r["tid"] = tid
            out.append(r)
        tid += 1
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    import hashlib

    Path(args.out + ".meta.json").write_text(json.dumps({
        "splitter_sha1": hashlib.sha1((ROOT / "florence/clauses.py").read_bytes()).hexdigest()[:12],
        "seed": args.seed, "turns": tid, "clauses": len(out)}))
    print(f"{tid} turns, {len(out)} clauses -> {args.out} (dropped {dropped} turns overlapping held-out text)")
    for head in ("kind", "status", "intent"):
        c = collections.Counter(r[head] for r in out)
        print(head, " ".join(f"{k}={c[k]}" for k in (KINDS if head == "kind" else STATUSES if head == "status" else INTENT_LABELS)))
    log = [r for r in out if r["intent"] == "log" and r["kind"] != "none"]
    traps = sum(r["status"] != "happened" for r in log)
    print(f"traps (log, kind!=none, status!=happened): {traps}/{len(log)} = {traps / max(1, len(log)):.0%}")


if __name__ == "__main__":
    main()
