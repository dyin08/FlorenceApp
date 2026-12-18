"""Split a cleaned message into clauses.

The model labels clauses, so this splitter defines what a clause looks like for
both training data and run time. It over-splits on purpose; the reader merges
fragments that carry no event of their own ("at lunch", "about 2 min") back
onto a neighbouring event.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Clause:
    text: str      # the clause as written, trimmed
    start: int     # offset into the message body
    end: int
    conj: str | None = None  # a joining word removed from the front ("and", "but")


_ABBREV = {"dr", "mr", "mrs", "ms", "st", "vs", "approx", "a.m", "p.m", "e.g", "i.e"}  # "2 min." ends a sentence in a text

# Phrases whose "and" must not split.
_PROTECT = re.compile(
    r"\b(?:and a half|on and off|off and on|in and out|back and forth|up and down|here and there|"
    r"now and then|over and over|again and again|on and on|mac and cheese|pb and j|"
    r"peanut butter and jelly|bread and butter|rock and roll|morning and (?:night|evening|bedtime)|am and pm|"
    r"day and night|breakfast and (?:dinner|bedtime)|"
    r"(?:since|by|until|till|til|back|from|before|after) then|"
    r"between \S+(?: \S+)? and)\b",
    re.I,
)

# "2 seizures today one at lunch and one at dinner": each "one at ..." is its own clause.
_ENUM = re.compile(r"\s+(?=(?:one|another(?:\s+one)?|the\s+(?:first|second|third|other|next|last)\s+one)\s+"
                   r"(?:at|in|during|before|after|around|right\s+after|this|on|when|while)\b)", re.I)
_ENUM_NO_CUT_AFTER = {"had", "has", "have", "having", "only", "just", "was", "a", "any", "no", "for", "the", "another",
                      "every", "at", "of", "than", "that", "which", "this", "is", "and", "but", "then", "also", "&", "+"}

_BREAK = re.compile(
    r"\n+"                        # line breaks
    r"|\.{2,}|\u2026"             # ellipses
    r"|[!?;]+"                    # sentence enders
    r"|(?<!\d),|,(?!\d)"          # commas, except 1,000
    r"|\s+-{1,2}\s+"              # spaced dashes
    r"|\.(?=\s|$)"                # a full stop before a space or the end
    r"|\s+(?:and then|and also|and|but|also|plus|then|&|\+)\s+"
    r"|\s+so\s+(?=(?:he|sam|we|i)\b)",      # "didnt fall back asleep til 4 so he napped after school"
    re.I,
)

_TRIM = " \t\n\"'()[]{}*-_~,.:"
_CONJ_ONLY = {"and", "then", "and then", "also", "plus", "but", "so", "&", "+", "and also", "or"}


def _is_abbrev_stop(text: str, dot: int) -> bool:
    m = re.search(r"([A-Za-z.]+)$", text[:dot])
    return bool(m) and m.group(1).lower().rstrip(".") in _ABBREV


def _keep_drug_lists(text: str, cuts: list) -> list:
    """'kep + cloba givn 8:30', 'keppra and clobazam at 8': two drug names joined are one dose, not two clauses."""
    from .quantities import DRUGS
    kept, last = [], 0
    for s, e, conj in cuts:
        left = text[last:s].strip(_TRIM).lower()
        right = re.match(r"\s*([a-z]+)", text[e:].lower())
        if conj in {"and", "&", "+", "plus"} and left and left.split()[-1] in DRUGS and right and right.group(1) in DRUGS:
            continue
        kept.append((s, e, conj))
        last = e
    return kept


def split_clauses(text: str) -> list[Clause]:
    if not text:
        return []
    protected = [(m.start(), m.end()) for m in _PROTECT.finditer(text)]
    cuts: list[tuple[int, int, str | None]] = []
    for m in _BREAK.finditer(text):
        s, e = m.start(), m.end()
        if any(s < pe and e > ps for ps, pe in protected):
            continue
        tok = m.group(0)
        if tok == "." and _is_abbrev_stop(text, s):
            continue
        conj = tok.strip().lower() if tok.strip().isalpha() or tok.strip() in {"&", "+"} else None
        cuts.append((s, e, conj))
    for m in _ENUM.finditer(text):
        prev = re.search(r"([\w'&+]+)\W*$", text[:m.start()])
        if prev and prev.group(1).lower() not in _ENUM_NO_CUT_AFTER and \
                re.search(r"\b(?:seizures|szs|sz's|fits|ones)\b", text[:m.start()], re.I):
            cuts.append((m.start(), m.end(), None))
    cuts.sort()
    cuts = _keep_drug_lists(text, cuts)

    out: list[Clause] = []
    pos = 0
    pending_conj: str | None = None
    for s, e, conj in cuts + [(len(text), len(text), None)]:
        piece = text[pos:s]
        lead = len(piece) - len(piece.lstrip(_TRIM))
        trail = len(piece.rstrip(_TRIM))
        if trail > lead and piece[lead:trail].lower() not in _CONJ_ONLY:
            out.append(Clause(text=piece[lead:trail], start=pos + lead, end=pos + trail, conj=pending_conj))
            pending_conj = None
        elif trail > lead:
            conj = conj or piece[lead:trail].lower()  # "and then a bigger one": the leading "and" is a joiner
        pending_conj = conj or pending_conj
        pos = e
    return out


if __name__ == "__main__":
    import sys

    for line in sys.argv[1:]:
        for c in split_clauses(line):
            print(f"[{c.start}:{c.end}] conj={c.conj!r} {c.text!r}")
