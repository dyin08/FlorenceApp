"""The time table: 44 phrases resolved against fixed message times."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from florence.timeparse import resolve

TZ = "America/Los_Angeles"
Z = ZoneInfo(TZ)


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=Z)


B = at(2026, 12, 17, 21)          # Thu 9:00pm
FRI_0130 = at(2026, 12, 18, 1, 30)
FRI_0700 = at(2026, 12, 18, 7)
FRI_0410 = at(2026, 12, 18, 4, 10)
FRI_0800 = at(2026, 12, 18, 8)
FRI_0030 = at(2026, 12, 18, 0, 30)
FRI_0200 = at(2026, 12, 18, 2)
THU_0900 = at(2026, 12, 17, 9)

D = date

CASES = [
    # id, phrase, anchor, mode, expected dict (subset)
    (1, "today", B, "log", dict(date_start=D(2026, 12, 17), precision="day")),
    (2, "this morning", B, "log", dict(date_start=D(2026, 12, 17), part="morning", precision="part_of_day")),
    (3, "at lunch", B, "log", dict(date_start=D(2026, 12, 17), part="midday")),
    (4, "yesterday", B, "log", dict(date_start=D(2026, 12, 16), precision="day")),
    (5, "last night", B, "log", dict(date_start=D(2026, 12, 16), part="night")),
    (6, "last night", FRI_0700, "log", dict(date_start=D(2026, 12, 17), part="night")),
    (7, "tonight", B, "log", dict(date_start=D(2026, 12, 17), part="night")),
    (8, "today", FRI_0130, "log", dict(date_start=D(2026, 12, 17), flag="day_boundary")),
    (9, "this morning", FRI_0130, "log", dict(date_start=D(2026, 12, 17), part="morning", flag="day_boundary")),
    (10, "tonight", FRI_0130, "log", dict(date_start=D(2026, 12, 17), part="night")),
    (11, "yesterday", FRI_0130, "log", dict(date_start=D(2026, 12, 16))),
    (12, "today", FRI_0410, "log", dict(date_start=D(2026, 12, 18))),
    (13, "monday", B, "log", dict(date_start=D(2026, 12, 14))),
    (14, "thursday", B, "log", dict(date_start=D(2026, 12, 17))),
    (15, "last thursday", B, "log", dict(date_start=D(2026, 12, 10))),
    (16, "friday", B, "log", dict(date_start=D(2026, 12, 11))),
    (17, "friday", B, "appt", dict(date_start=D(2026, 12, 18))),
    (18, "next friday", B, "appt", dict(date_start=D(2026, 12, 18), flag="next_ambiguous")),
    (19, "the 3rd", B, "log", dict(date_start=D(2026, 12, 3))),
    (20, "the 20th", B, "log", dict(date_start=D(2026, 11, 20))),
    (21, "the 20th", B, "appt", dict(date_start=D(2026, 12, 20))),
    (22, "3 days ago", B, "log", dict(date_start=D(2026, 12, 14))),
    (23, "an hour ago", B, "log", dict(date_start=D(2026, 12, 17), time_local="20:00", precision="approx_time")),
    (24, "2 hours ago", FRI_0030, "log", dict(date_start=D(2026, 12, 17), time_local="22:30")),
    (25, "at 7", B, "log", dict(date_start=D(2026, 12, 17), time_local="19:00", precision="minute")),
    (26, "at 7", FRI_0800, "log", dict(date_start=D(2026, 12, 18), time_local="07:00")),
    (27, "at 10", B, "log", dict(date_start=D(2026, 12, 17), time_local="10:00")),
    (28, "at 10pm today", B, "log", dict(ask="future")),
    (29, "before school", B, "log", dict(date_start=D(2026, 12, 17), part="morning")),
    (30, "after school", B, "log", dict(date_start=D(2026, 12, 17), part="afternoon")),
    (31, "this afternoon", THU_0900, "log", dict(ask="future")),
    (32, "all week", B, "log", dict(date_start=D(2026, 12, 14), date_end=D(2026, 12, 17), precision="range")),
    (33, "since tuesday", B, "log", dict(date_start=D(2026, 12, 15), date_end=D(2026, 12, 17), precision="range")),
    (34, "last week", B, "log", dict(date_start=D(2026, 12, 7), date_end=D(2026, 12, 13), precision="week")),
    (35, "the other day", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (351, "over the weekend", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (352, "having more of them lately", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (353, "99999999 days ago", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (354, "99999999999 minutes ago", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (355, "9999999 hours ago", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (356, "on the 31st", B, "log", dict(date_start=None, precision="undated", ask="day")),
    (36, "tomorrow", B, "log", dict(ask="future")),
    (37, "tomorrow", B, "appt", dict(date_start=D(2026, 12, 18))),
    (38, "on jan 5", B, "log", dict(date_start=D(2026, 1, 5), ask="old")),
    (39, "an hour ago", at(2026, 3, 8, 3, 30), "log", dict(date_start=D(2026, 3, 8), time_local="01:30")),
    (40, "at 2:30 this morning", at(2026, 3, 8, 9), "log", dict(date_start=D(2026, 3, 8), time_local="02:30", flag="dst_gap")),
    (41, "at 1:30 last night", at(2026, 11, 1, 8), "log", dict(date_start=D(2026, 11, 1), time_local="01:30", flag="dst_fold")),
    (42, "last night", at(2026, 11, 1, 8), "log", dict(date_start=D(2026, 10, 31), part="night")),
    (43, "no seizures today", FRI_0200, "log", dict(date_start=D(2026, 12, 17), flag="day_boundary")),
    (44, "a couple minutes ago", B, "log", dict(date_start=D(2026, 12, 17), time_local="20:58")),
]


@pytest.mark.parametrize("cid,phrase,anchor,mode,exp", CASES, ids=[f"{c[0]}-{c[1]}" for c in CASES])
def test_time_table(cid, phrase, anchor, mode, exp):
    ref = resolve(phrase, anchor, TZ, mode=mode)
    for k, v in exp.items():
        if k == "flag":
            assert v in ref.flags, (phrase, ref)
        else:
            assert getattr(ref, k) == v, (phrase, k, getattr(ref, k), ref)


def test_no_time_words_defaults_to_today():
    ref = resolve("he had a seizure", B, TZ)
    assert ref.date_start == D(2026, 12, 17) and not ref.explicit


def test_counts_and_lengths_are_not_clock_times():
    ref = resolve("2 seizures about 2 min each", B, TZ)
    assert ref.time_local is None
