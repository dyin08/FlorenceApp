"""Text cleaning shared by storage, the reader, and the model."""
from __future__ import annotations

import re
import unicodedata

MAX_BODY = 4000

_BIDI_AND_INVISIBLE = dict.fromkeys(
    [
        0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF,  # zero-width
        0x200E, 0x200F, 0x061C,  # marks
        0x202A, 0x202B, 0x202C, 0x202D, 0x202E,  # embeddings and overrides
        0x2066, 0x2067, 0x2068, 0x2069,  # isolates
    ]
)
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201b": "'", "\u2032": "'",
                         "\u201c": '"', "\u201d": '"', "\u201f": '"', "\u2033": '"',
                         "\u2013": "-", "\u2014": " - ", "\u2212": "-"})
_SPACES = re.compile(r"[ \t\r\f\v\u00a0]+")
_NEWLINES = re.compile(r"\s*\n\s*")


def clean_text(raw: str) -> str:
    """Normalize a message body before storage.

    Removes invisible and direction-override characters, straightens quotes,
    collapses runs of spaces, and keeps single line breaks.
    """
    if raw is None:
        return ""
    s = unicodedata.normalize("NFKC", str(raw))
    s = s.translate(_BIDI_AND_INVISIBLE).translate(_QUOTES)
    s = "".join(ch for ch in s if ch == "\n" or unicodedata.category(ch)[0] != "C")
    s = _SPACES.sub(" ", s)
    s = _NEWLINES.sub("\n", s)
    s = _dictated_punctuation(s)
    return s.strip()  # callers refuse anything over MAX_BODY; nothing is cut


# Voice dictation that spells out punctuation: "at 7 tonight period it was about a minute"
_SPOKEN = re.compile(r"\s+(period|full\s+stop|comma|question\s+mark|exclamation\s+(?:point|mark)|new\s+(?:line|paragraph))"
                     r"(?=\s+[A-Za-z]|\s*$)", re.I)
_SPOKEN_MARK = {"period": ".", "full stop": ".", "comma": ",", "question mark": "?", "exclamation point": "!",
                "exclamation mark": "!", "new line": ".", "new paragraph": "."}
_NOT_DICTATION = re.compile(r"(?:\b(?:a|the|this|that|each|one|every|his|her|my|your|whole|time|trial|grace|waiting|"
                            r"free|school|class|first|second|third|last|next|lunch|study|cool-?down|rest)\s*)$", re.I)


def _dictated_punctuation(s: str) -> str:
    if len(_SPOKEN.findall(s)) < 1:
        return s
    out, pos = [], 0
    for m in _SPOKEN.finditer(s):
        if _NOT_DICTATION.search(s[:m.start()]):
            continue  # "a period of time", "first period": the word, not a mark
        out.append(s[pos:m.start()])
        out.append(_SPOKEN_MARK[re.sub(r"\s+", " ", m.group(1).lower())])
        pos = m.end()
    out.append(s[pos:])
    return "".join(out)


def is_blank(s: str) -> bool:
    return not s or not s.strip()


_WORD = re.compile(r"[a-z0-9']+")


def words(s: str) -> list[str]:
    return _WORD.findall(s.lower())
