"""Commit a turn: answers, corrections, removals, undo, saves, questions and replies,
all in one transaction with the turn's state."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import gates, record, reply
from .db import DB, clock, iso, j, parse_iso, unj
from .quantities import find_durations, parse_count
from .reader import parse_answer, read_turn, is_stray_digit
from .record import Changeset, Conflict
from .timeparse import effective_day, resolve

YESNO = {"kind", "confirm_seizure", "add_question", "remove_confirm", "was_it_child"}


class LazyChangeset:
    """Created on the first write, so undo and 'that' never see the turn's own changes."""

    def __init__(self, conn, family_id, kind, now, turn_id=None):
        self.args = (conn, family_id, kind, now, turn_id)
        self.cs: Changeset | None = None

    def __getattr__(self, name):
        if self.cs is None:
            conn, fid, kind, now, tid = self.args
            self.cs = Changeset(conn, fid, kind, now, turn_id=tid)
        return getattr(self.cs, name)

    def finish(self, summary):
        return self.cs.finish(summary) if self.cs else None


class Ctx:
    def __init__(self, conn, fam, turn_id, now):
        self.conn, self.fam, self.turn_id, self.now = conn, fam, turn_id, now
        self.today, _ = effective_day(now, fam["tz"], fam["day_boundary"])
        self.cs = LazyChangeset(conn, fam["id"], "turn", now, turn_id)
        self.out: list[tuple[str, dict]] = []
        self.saved: list[int] = []
        self.notes: list[str] = []
        self.asked = False

    @property
    def fid(self):
        return self.fam["id"]

    def say(self, text: str, meta: dict | None = None):
        self.out.append((text, meta or {}))

    def card(self, eid: int) -> dict:
        e = record.current(self.conn, eid)
        return {"entry": eid, "rev": e["head_rev"], "line": reply.line(e, self.today), "day": reply.day_of(e, self.today),
                "kind": e["kind"], "status": e["status"]}

    def ask(self, kind: str, prompt: str, options: list[dict], payload: dict, entry_id=None, entry_rev=None,
            only_if_free: bool = False):
        if only_if_free and record.open_question(self.conn, self.fid) is not None:
            return None
        options = options + [{"id": "x", "label": "not sure" if kind in {"day", "med_meaning", "zero_conflict"} else "leave it"}] \
            if not any(o["id"] == "x" for o in options) else options
        qid, opened = record.ask(self.conn, self.fid, kind, prompt, options, payload, self.now, entry_id, entry_rev)
        if opened:
            self.asked = True
            self._emit_question(qid)
        return qid

    def _emit_question(self, qid: int):
        qrow = self.conn.execute("SELECT * FROM pending_questions WHERE id=?", (qid,)).fetchone()
        opts = unj(qrow["options"], [])
        self.say(reply.question_text(qrow["prompt"], opts), {"kind": "question", "question": {"id": qid, "options": opts}})
        self.out[-1][1]["_qid"] = qid


# ----------------------------------------------------------------- process

def process_turn(db: DB, turn_id: int, now: datetime | None = None) -> None:
    """Claim the turn, read it with no lock held (the model runs here), then commit under the lock."""
    with db.lock:
        turn = db.q1("SELECT * FROM turns WHERE id=?", (turn_id,))
        if turn is None or turn["state"] in {"done", "failed", "processing"}:
            return
        fam = db.q1("SELECT * FROM families WHERE id=?", (turn["family_id"],))
        msgs = db.q("SELECT * FROM messages WHERE turn_id=? AND direction='in' ORDER BY id", (turn_id,))
        now = now or clock.now()
        with db.tx() as conn:
            conn.execute("UPDATE turns SET state='processing', attempts=attempts+1 WHERE id=?", (turn_id,))

    pre, pre_ids = None, [m["id"] for m in msgs if not m["answer_to"]]
    prior = _prior_text(db, fam["id"], msgs)
    if unj(turn["reader_json"]) is None and pre_ids:
        try:
            pre = read_turn([_msg_for_reader(m) for m in msgs if not m["answer_to"]], fam["tz"], fam["day_boundary"], prior,
                            household=_household(fam))
        except Exception:  # noqa: BLE001  read again under the lock, where a failure is recorded
            pre = None

    with db.lock:
        try:
            with db.tx() as conn:
                if conn.execute("SELECT state FROM turns WHERE id=?", (turn_id,)).fetchone()["state"] != "processing":
                    return
                ctx = Ctx(conn, fam, turn_id, now)
                record.expire_open(conn, fam["id"], now)
                promoted = record.promote_next(conn, fam["id"], now)
                to_read = []
                for m in msgs:
                    if not _maybe_answer(ctx, m):
                        to_read.append(m)
                reading = unj(turn["reader_json"])
                if reading is None:
                    if pre is not None and [m["id"] for m in to_read] == pre_ids:
                        reading = pre
                    else:  # a typed answer took one of the texts: read the rest again
                        reading = read_turn([_msg_for_reader(m) for m in to_read], fam["tz"], fam["day_boundary"], prior,
                                            household=_household(fam)) if to_read \
                            else {"version": "none", "items": [], "clauses": [], "model": None}
                    conn.execute("UPDATE turns SET reader_json=?, reader_version=? WHERE id=?",
                                 (j(reading), reading["version"], turn_id))
                if promoted is not None and not ctx.asked:
                    ctx._emit_question(promoted["id"])
                    ctx.asked = True
                _apply_items(ctx, reading, to_read)
                summary = "; ".join(reply.line(record.current(conn, e), ctx.today) for e in ctx.saved[:4]) or "change"
                ctx.cs.finish(summary)
                _write_out(conn, ctx, turn_id)
                conn.execute("UPDATE turns SET state='done', done_at=?, error=NULL WHERE id=?", (iso(now), turn_id))
        except Exception as ex:  # noqa: BLE001
            _fail(db, turn, fam, now, ex)


def _fail(db: DB, turn, fam, now: datetime, ex: Exception):
    with db.tx() as conn:
        t = conn.execute("SELECT attempts FROM turns WHERE id=?", (turn["id"],)).fetchone()
        if t["attempts"] >= 3:
            conn.execute("UPDATE turns SET state='failed', error=? WHERE id=?", (repr(ex)[:500], turn["id"]))
            conn.execute("INSERT OR IGNORE INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, "
                         "time_source, turn_id, meta) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (fam["id"], "out", f"t{turn['id']}-fail", reply.FAILED, reply.FAILED, iso(now), iso(now), "server",
                          turn["id"], j({"kind": "failed"})))
        else:
            conn.execute("UPDATE turns SET state='retry', error=?, next_attempt_at=? WHERE id=?",
                         (repr(ex)[:500], iso(now + timedelta(seconds=2 ** t["attempts"])), turn["id"]))


def _prior_text(db: DB, family_id: int, msgs) -> str:
    """Her texts from the half hour before this turn: context for "nothing since then", never re-filed."""
    if not msgs:
        return ""
    first = msgs[0]
    since = iso(parse_iso(first["received_at"]) - timedelta(minutes=30))
    with db.lock:
        rows = db.q("SELECT body FROM messages WHERE family_id=? AND direction='in' AND id<? AND received_at>=? "
                    "AND answer_to IS NULL ORDER BY id DESC LIMIT 3", (family_id, first["id"], since))
    return "\n".join(r["body"] for r in reversed(rows))


def _msg_for_reader(m) -> dict:
    return {"id": m["id"], "body": m["body"], "anchor_at": parse_iso(m["anchor_at"]), "time_source": m["time_source"]}


def _write_out(conn, ctx: Ctx, turn_id: int):
    for i, (text, meta) in enumerate(ctx.out):
        qid = meta.pop("_qid", None)
        cur = conn.execute(
            "INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, turn_id, meta) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ctx.fid, "out", f"t{turn_id}-{i}", text, text[:4000], iso(ctx.now), iso(ctx.now), "server", turn_id, j(meta)))
        if qid:
            record.set_asked_message(conn, qid, cur.lastrowid)


# ----------------------------------------------------------------- answers

def _maybe_answer(ctx: Ctx, m) -> bool:
    """True when the message was an answer (or a stray digit) and needs no reading."""
    conn = ctx.conn
    oq = record.open_question(conn, ctx.fid)
    if m["answer_to"]:
        q = conn.execute("SELECT * FROM pending_questions WHERE id=? AND family_id=?", (m["answer_to"], ctx.fid)).fetchone()
        if q is None or q["status"] != "open":
            ctx.say("that question is already closed, so i didn't change anything.")
            return True
        _answer(ctx, q, m["option_id"], "", m)
        return True
    if oq is not None:
        opts = unj(oq["options"], [])
        n, rest = parse_answer(m["body"], len(opts))
        if n is not None and (n != 1 and n != 2 or not _is_yesno_word(m["body"]) or oq["kind"] in YESNO):
            oid = "x" if n == 0 else next((o["id"] for o in opts if o["n"] == n), None)
            if oid:
                _answer(ctx, oq, oid, rest, m)
                return True
        if oq["kind"] == "day" and _typed_day(ctx, oq, m):
            return True
    if is_stray_digit(m["body"]):
        ctx.say(reply.STRAY_DIGIT.format(d=m["body"].strip().rstrip(".!")))
        return True
    return False


def _is_yesno_word(text: str) -> bool:
    return not re.match(r"^\s*\d", text or "")


_ASKS_US = re.compile(r"\s*(?:what|how|why|who|where|can|could|would|did\s+(?:i|you)|do\s+you|does|is\s+it|should|will)\b", re.I)


def _typed_day(ctx: Ctx, q, m) -> bool:
    from .cues import kind_hits
    if kind_hits(m["body"]) or _ASKS_US.match(m["body"]):
        return False  # "what did i log today" is a question to Florence, not the day
    ref = resolve(m["body"], parse_iso(m["anchor_at"]), ctx.fam["tz"], boundary=ctx.fam["day_boundary"], default=None)
    if not (ref.explicit and ref.date_start) or ref.ask:
        return False
    payload = unj(q["payload"], {})
    payload["typed"] = {"op": "set", "fields": {"date_start": ref.date_start.isoformat(), "date_end": ref.date_end.isoformat()},
                        "then": payload.get("then")}
    conn = ctx.conn
    conn.execute("UPDATE pending_questions SET payload=? WHERE id=?", (j(payload), q["id"]))
    q = conn.execute("SELECT * FROM pending_questions WHERE id=?", (q["id"],)).fetchone()
    _answer(ctx, q, "typed", "", m)
    return True


def _answer(ctx: Ctx, q, option_id: str, rest: str, m):
    conn = ctx.conn
    payload = unj(q["payload"], {})
    op = payload.get(option_id) or {"op": "nothing"}
    record.close_question(conn, q["id"], "answered", ctx.now)
    conn.execute("UPDATE messages SET meta=json_set(coalesce(meta,'{}'), '$.answered', ?) WHERE id=?", (q["id"], m["id"]))
    eid, erev = q["entry_id"], q["entry_rev"]
    if eid and op["op"] in {"set", "set_then_day"}:
        cur = record.current(conn, eid)
        if cur is None or cur["head_rev"] != erev or cur["status"] != "active":
            ctx.say("that entry changed since i asked, so i left it as it is now.")
            _next_question(ctx)
            return
    kind = op["op"]
    if kind == "nothing":
        msg = {"day": "ok, i'll leave it without a date. you can set it in the log tab.",
               "med_meaning": "ok, i'll leave it as you said it, not as a change."}.get(q["kind"], "ok, i left it as is.")
        ctx.say(msg)
    elif kind in {"set", "set_then_day"}:
        fields = dict(op.get("fields") or {})
        if q["kind"] == "med_meaning" and kind == "set_then_day":
            ref = resolve(rest, parse_iso(m["anchor_at"]), ctx.fam["tz"], boundary=ctx.fam["day_boundary"], default=None) if rest else None
            if ref is not None and ref.explicit and ref.date_start and not ref.ask:
                fields.update({"date_start": ref.date_start.isoformat(), "date_end": ref.date_end.isoformat(),
                               "precision": "day", "confirmed": 1})
                kind = "set"
        if "date_start" in fields and "precision" not in fields:
            cur = record.current(conn, eid)
            fields["precision"] = "part_of_day" if cur.get("part") else "day"
            if cur.get("time_local"):
                fields["precision"] = "minute"
        if kind == "set" and op.get("then"):
            fields.update(op["then"])
        try:
            ctx.cs.revise(eid, erev, fields)
        except Conflict:
            ctx.say("that entry changed since i asked, so i left it as it is now.")
            _next_question(ctx)
            return
        after = record.current(conn, eid)
        ctx.saved.append(eid)
        if kind == "set_then_day":
            ctx.say(f"ok, {reply.line(after, ctx.today)}.", {"kind": "readback", "cards": [ctx.card(eid)]})
            _ask_day(ctx, eid, "which day did it change?", then={"confirmed": 1}, start_offset=1)
            return
        ctx.say(f"got it. {reply.day_of(after, ctx.today)}: {reply.line(after, ctx.today)}.",
                {"kind": "readback", "cards": [ctx.card(eid)]})
    elif kind == "retract_many":
        done = []
        for e_id, e_rev in op["entries"]:
            before = record.current(conn, e_id)
            try:
                ctx.cs.retract(e_id, e_rev)
                done.append(before)
            except Conflict:
                pass
        if done:
            ctx.say("removed from the log: " + "; ".join(f"{reply.day_of(b, ctx.today)}, {reply.line(b, ctx.today)}" for b in done)
                    + ". your texts are kept.", {"kind": "readback"})
        else:
            ctx.say("those changed since i asked, so i left them.")
    elif kind == "revise":
        before = record.current(conn, op["entry"])
        try:
            ctx.cs.revise(op["entry"], op["rev"], op["changes"])
        except Conflict:
            ctx.say("that entry changed since i asked, so i left it as it is now.")
            _next_question(ctx)
            return
        after = record.current(conn, op["entry"])
        ctx.say(reply.fixed(before, after, ctx.today), {"kind": "readback", "cards": [ctx.card(op["entry"])]})
    elif kind == "create":
        eid2 = ctx.cs.create(op["fields"])
        ctx.saved.append(eid2)
        e = record.current(conn, eid2)
        ctx.say(reply.saved([e], ctx.today), {"kind": "readback", "cards": [ctx.card(eid2)]})
    _next_question(ctx)


def _next_question(ctx: Ctx):
    nq = record.promote_next(ctx.conn, ctx.fid, ctx.now)
    if nq is not None:
        ctx._emit_question(nq["id"])
        ctx.asked = True


def _day_options(today: date, start_offset: int = 1) -> list[dict]:
    out = []
    for k in range(start_offset, start_offset + 3):
        d = today - timedelta(days=k)
        out.append({"id": d.isoformat(), "label": d.strftime("%a %b ").lower() + str(d.day)})
    return out


def _ask_day(ctx: Ctx, eid: int, prompt: str, then: dict | None = None, start_offset: int = 1):
    e = record.current(ctx.conn, eid)
    opts = _day_options(ctx.today, start_offset)
    payload = {o["id"]: {"op": "set", "fields": {"date_start": o["id"], "date_end": o["id"]}, "then": then} for o in opts}
    payload["x"] = {"op": "nothing"}
    payload["then"] = then
    ctx.ask("day", prompt, opts, payload, entry_id=eid, entry_rev=e["head_rev"])


# ------------------------------------------------------------------- items

def _apply_items(ctx: Ctx, reading: dict, msgs) -> None:
    items = reading.get("items") or []
    child, parent = ctx.fam["child_name"], ctx.fam["parent_name"]
    logs = [it for it in items if it["type"] == "log"]
    others = [it for it in items if it["type"] not in {"log", "chat"}]
    chats = [it for it in items if it["type"] == "chat"]
    gated = any("gates" in (unj(m["meta"], {}) or {}) for m in msgs)
    if not items and msgs and not ctx.out:
        if not gated and any(re.search(r"[a-z0-9]", m["body"], re.I) for m in msgs):
            ctx.say(reply.OFF_TOPIC.format(child=child.lower()))
        return
    if chats and not logs and not others and not ctx.out:
        ctx.say(reply.chat(chats[0]["text"], parent, child))

    if logs and not others and all(it.get("fragment") for it in logs) and _merge_fragment(ctx, logs):
        return
    # clauses apply in the order she wrote them: "seizure at lunch. undo" takes back that save
    batch: list[dict] = []
    for it in items:
        t = it["type"]
        if t == "chat":
            continue
        if t == "log":
            batch.append(it)
            continue
        if batch:
            _save_logs(ctx, batch)
            batch = []
        if t == "undo":
            if ctx.cs.cs is not None:
                ctx.cs.finish("; ".join(reply.line(record.current(ctx.conn, e), ctx.today) for e in ctx.saved[:4]) or "change")
                ctx.cs = LazyChangeset(ctx.conn, ctx.fid, "turn", ctx.now, ctx.turn_id)
                ctx.saved = []
            _undo(ctx)
        elif t == "remove":
            _remove(ctx, it)
        elif t == "correct":
            _correct(ctx, it)
        elif t == "recall":
            _recall(ctx, it)
        elif t == "onepager":
            _onepager(ctx, it)
        elif t == "visit":
            _set_visit(ctx, it)
        elif t == "advice":
            words = it["text"]
            if any(gates.happening_now(m["body"]) for m in msgs):
                continue  # a seizure going on now: the 911 reply already answered "what do i do"
            if record.open_question(ctx.conn, ctx.fid) is not None:
                ctx.say(reply.ADVICE + " to add it to his questions, text 'ask the neuro' and the question.")
                continue
            ctx.say(reply.ADVICE)
            ctx.ask("add_question", "add it to your questions for his next visit?",
                    [{"id": "y", "label": "yes"}, {"id": "n", "label": "no"}],
                    {"y": {"op": "create", "fields": {"kind": "doctor_question", "words": words, "sources": it["sources"],
                                                      "date_start": ctx.today.isoformat(), "date_end": ctx.today.isoformat(),
                                                      "precision": "day"}},
                     "n": {"op": "nothing"}, "x": {"op": "nothing"}})
    if batch:
        _save_logs(ctx, batch)


FRAGMENT_WINDOW = timedelta(minutes=10)


def _household(fam) -> tuple[str, ...]:
    raw = fam["household"] if "household" in fam.keys() else None
    return tuple(n.strip() for n in (raw or "").split(",") if n.strip())


def _merge_fragment(ctx: Ctx, logs: list[dict]) -> bool:
    """'at lunch' or 'like 2 min' sent after a save adds to that entry instead of becoming a note."""
    cs = ctx.conn.execute("SELECT * FROM changesets WHERE family_id=? AND kind IN ('turn','answer') AND reverted_by IS NULL "
                          "ORDER BY id DESC LIMIT 1", (ctx.fid,)).fetchone()
    if cs is None or ctx.now - parse_iso(cs["created_at"]) > FRAGMENT_WINDOW:
        return False
    ids = [it["entry"] for it in unj(cs["items"], [])]
    live = [e for e in (record.current(ctx.conn, i) for i in ids) if e and e["status"] == "active"]
    if len(live) != 1 or live[0]["kind"] not in {"seizure", "fall", "sleep", "mood_behavior", "illness"}:
        return False
    target = live[0]
    ch: dict = {}
    for it in logs:
        f = it["fields"]
        if f.get("time_text") and f.get("date_start"):
            same_day = f["date_start"] == target.get("date_start")
            ch.update({k: f.get(k) for k in ("part", "time_local", "time_text")})
            ch["precision"] = f["precision"] if same_day or not target.get("date_start") else target["precision"]
            names_day = re.search(r"\b(?:today|tonight|tonite|yesterday|yday|last\s+night|this\s+(?:morning|afternoon|evening)|"
                                  r"mon|tue|wed|thu|fri|sat|sun)", " ".join(it["words"] for it in logs), re.I)
            if not target.get("date_start") or (not same_day and f["precision"] != "part_of_day" and names_day
                                                and target["kind"] != "sleep"):
                # "like 8pm to 6:30" after "slept great last night" refines the night, it doesn't move it
                ch.update({"date_start": f["date_start"], "date_end": f["date_end"], "precision": f["precision"]})

        if f.get("duration_s") is not None or f.get("duration_text"):
            ch.update({k: f.get(k) for k in ("duration_s", "duration_max_s", "duration_bound", "duration_approx", "duration_text")})
    if not ch and not all(it["kind"] == "note" and not it.get("note_reason") for it in logs):
        return False  # "he doesn't remember what time, just said it was short" adds its words to the save before
    ch["words"] = (target.get("words") or "") + " ... " + " ... ".join(it["words"] for it in logs)
    ch["sources"] = (target.get("sources") or []) + [s for it in logs for s in it["sources"]]
    ctx.cs.revise(target["entry_id"], target["head_rev"], ch)
    after = record.current(ctx.conn, target["entry_id"])
    ctx.saved.append(target["entry_id"])
    ctx.say(f"added to {reply.day_of(after, ctx.today)}: {reply.line(after, ctx.today)}.",
            {"kind": "readback", "cards": [ctx.card(target["entry_id"])]})
    return True


def _fields_for_create(it: dict) -> dict:
    f = dict(it["fields"])
    f.update({"kind": it["kind"], "certainty": it.get("certainty") or "sure", "words": it["words"],
              "sources": it["sources"], "note_reason": it.get("note_reason")})
    return f


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _is_repeat(ctx: Ctx, it: dict) -> bool:
    """The same words sent again within 10 minutes: maybe a double send, maybe a second seizure."""
    src = (it.get("sources") or [{}])[0].get("m")
    row = ctx.conn.execute("SELECT body FROM messages WHERE id=?", (src,)).fetchone() if src is not None else None
    if row is None or not _norm(row["body"]):
        return False
    since = iso(ctx.now - timedelta(minutes=10))
    for r in ctx.conn.execute("SELECT body FROM messages WHERE family_id=? AND direction='in' AND id<? AND received_at>=? "
                              "AND answer_to IS NULL", (ctx.fid, src, since)):
        if _norm(r["body"]) == _norm(row["body"]):
            return True
    return False


_BACKREF = re.compile(r"\b(?:before|after|since|during|following)\s+(?:the|his|her|that|this)\s+(?:seizure|episode)\b|\baura\b", re.I)
_BACKREF_AFTER = re.compile(r"\b(?:after|since|following)\s+(?:the|his|her|that|this)\s+(?:seizure|episode)\b", re.I)
_ASKS_BACK = re.compile(r"\s*(?:was|is|were|are|did|does|do|could|can|would|should|what|why|how|when)\b", re.I)  # "was that a focal seizure?"
_ONE_MORE = re.compile(r"\b(?:another|second|2nd|third|3rd|again|one\s+more)\b", re.I)


_ASKS_IF_SEIZURE = re.compile(  # "was that a seizure?", "is this a seizure or a tic", "how long is too long for a seizure"
    r"^\s*(?:(?:and|also|oh|ok|so|um+|wait)\s*,?\s+)?(?:was|is|were|could|did|does|do|can|would|what|how|why)\s+"
    r"(?:that|this|it|those|these)\b[^.!]*\b(?:seizures?|sz)\b|^\s*how\s+long\s+is\s+too\s+long\b", re.I)


def _refers_back(ctx: Ctx, it: dict) -> bool:
    """"aura before the seizure", "so sleepy after the seizure": likely about a seizure already saved that day, not a new one."""
    words = it.get("words") or ""
    day = (it.get("fields") or {}).get("date_start")
    if not day or _ONE_MORE.search(words) or not (_BACKREF.search(words) or _ASKS_BACK.match(words)):
        return False
    return any(e.get("count_min") != 0 and e["precision"] != "undated" and e.get("certainty") != "unsure" and not e.get("note_reason")
               for e in record.active_entries(ctx.conn, ctx.fid, ["seizure"], day, day))


def _save_logs(ctx: Ctx, logs: list[dict]):
    conn = ctx.conn
    created: list[tuple[int, dict]] = []
    replaced_zero: list[dict] = []
    for it in logs:
        if it["kind"] == "seizure" and not it.get("zero") and not it.get("note_reason") \
                and it.get("certainty", "sure") == "sure" and _is_repeat(ctx, it):
            it["certainty"], it["ask"] = "unsure", "repeat"  # "sam had a seizure", sent twice
        elif it["kind"] == "seizure" and not it.get("zero") and not it.get("note_reason") and not it.get("ask") \
                and it.get("certainty", "sure") == "sure" and _refers_back(ctx, it):
            it["certainty"], it["ask"] = "unsure", "backref"  # counted as possible until she says which
        elif it["kind"] == "seizure" and not it.get("zero") and not it.get("note_reason") and not it.get("ask") \
                and it.get("certainty", "sure") == "sure" and _ASKS_IF_SEIZURE.search(it.get("words") or ""):
            it["certainty"] = "unsure"  # she is asking whether it was one: possible, never counted
        f = _fields_for_create(it)
        if f["kind"] == "seizure" and f.get("date_start"):
            if f.get("count_min") == 0 and f.get("scope") == "day":
                pos = [e for e in record.active_entries(conn, ctx.fid, ["seizure"], f["date_start"], f["date_start"])
                       if e.get("count_min") != 0 and e["precision"] != "undated"]
                eid = ctx.cs.create(f)
                created.append((eid, it))
                if pos:
                    it["_conflict"] = pos
                continue
            if f.get("count_min") != 0 and f.get("certainty") == "sure":
                for z in record.active_entries(conn, ctx.fid, ["seizure"], f["date_start"], f["date_start"]):
                    if z.get("count_min") == 0 and z.get("scope") == "day" and z["date_start"] == f["date_start"]:
                        ctx.cs.retract(z["entry_id"], z["head_rev"])
                        replaced_zero.append(z)
        eid = ctx.cs.create(f)
        created.append((eid, it))
    ctx.saved += [eid for eid, _ in created]
    entries = [record.current(conn, eid) for eid, _ in created]
    text = reply.saved(entries, ctx.today)
    for z in replaced_zero:
        text += f"\nthat replaces 'no seizures' for {reply.day_of(z, ctx.today)}."
    ctx.say(text, {"kind": "readback", "cards": [ctx.card(eid) for eid, _ in created]})

    for eid, it in created:
        e = record.current(conn, eid)
        ask = it.get("ask")
        if it.get("_conflict"):
            pos = it["_conflict"]
            desc = reply.line(pos[0], ctx.today) if len(pos) == 1 else f"{len(pos)} seizure entries"
            ctx.ask("zero_conflict", f"you said no seizures {reply.day_of(e, ctx.today)}, but i have {desc} saved for that day. which is right?",
                    [{"id": "zero", "label": "no seizures, remove the saved one" if len(pos) == 1 else "no seizures, remove those"},
                     {"id": "keep", "label": "keep the seizure" if len(pos) == 1 else "keep them"}],
                    {"zero": {"op": "retract_many", "entries": [[p["entry_id"], p["head_rev"]] for p in pos]},
                     "keep": {"op": "retract_many", "entries": [[eid, e["head_rev"]]]}, "x": {"op": "nothing"}})
        elif ask == "day":
            what = {"seizure": "the seizure", "fall": "the fall", "med": "the change"}.get(e["kind"], "it")
            start = 0 if it.get("day_ask") in {"future", "old"} or "phone_clock_untrusted" in (e.get("time_flags") or []) else 1
            _ask_day(ctx, eid, f"which day was {what}?", start_offset=start)
        elif ask == "kind":
            c = parse_count(e["words"])
            durs = [d for d in find_durations(e["words"]) if not d.vague]
            yes = {"kind": "seizure", "note_reason": None, "count_min": c.min if c else 1, "count_max": c.max if c else 1,
                   "count_text": c.text if c else None}
            if durs:
                yes.update({"duration_s": durs[0].seconds, "duration_max_s": durs[0].max_seconds, "duration_bound": durs[0].bound,
                            "duration_approx": 1 if durs[0].approx else 0, "duration_text": durs[0].text})
            ctx.ask("kind", f"saved your words: {reply.q(e['words'])}. was it a seizure?",
                    [{"id": "y", "label": "yes"}, {"id": "n", "label": "no"}],
                    {"y": {"op": "set", "fields": yes}, "n": {"op": "set", "fields": {"note_reason": None}}, "x": {"op": "nothing"}},
                    entry_id=eid, entry_rev=e["head_rev"])
        elif ask == "repeat":
            ctx.ask("repeat", "you sent the same words a few minutes ago. is this the same seizure, or another one?",
                    [{"id": "same", "label": "the same one"}, {"id": "another", "label": "another one"}],
                    {"same": {"op": "retract_many", "entries": [[eid, e["head_rev"]]]},
                     "another": {"op": "set", "fields": {"certainty": "sure"}}, "x": {"op": "nothing"}},
                    entry_id=eid, entry_rev=e["head_rev"])
        elif ask == "backref":
            another = {"certainty": "sure"}
            if _BACKREF_AFTER.search(e.get("words") or ""):  # a length said about what came after is not the seizure's length
                another.update({"duration_s": None, "duration_max_s": None, "duration_bound": None, "duration_approx": 0,
                                "duration_text": None})
            ctx.ask("backref", f"i already have a seizure saved for {reply.day_of(e, ctx.today)}. is this about that one, or another one?",
                    [{"id": "same", "label": "that one"}, {"id": "another", "label": "another one"}],
                    {"same": {"op": "set", "fields": {"kind": "note", "certainty": "sure", "note_reason": None}},
                     "another": {"op": "set", "fields": another}, "x": {"op": "nothing"}},
                    entry_id=eid, entry_rev=e["head_rev"])
        elif ask == "was_it_child":
            child = ctx.fam["child_name"].lower()
            ctx.ask("was_it_child", f"i kept {reply.q(e['words'])} but didn't count it. was this {child}?",
                    [{"id": "y", "label": "yes"}, {"id": "n", "label": "no"}],
                    {"y": {"op": "set", "fields": {"note_reason": None, "certainty": "sure"}},
                     "n": {"op": "set", "fields": {"kind": "note", "note_reason": "not_about_child", "certainty": "sure"}},
                     "x": {"op": "nothing"}}, entry_id=eid, entry_rev=e["head_rev"])
        elif ask == "confirm_seizure":
            ctx.ask("confirm_seizure", f"i saved {reply.q(e['words'])} as a possible seizure. did {ctx.fam['child_name'].lower()} have one?",
                    [{"id": "y", "label": "yes"}, {"id": "n", "label": "no"}],
                    {"y": {"op": "set", "fields": {"certainty": "sure"}},
                     "n": {"op": "set", "fields": {"kind": "note", "certainty": "sure", "note_reason": None}},
                     "x": {"op": "nothing"}}, entry_id=eid, entry_rev=e["head_rev"])
        elif ask == "med_meaning":
            drug = reply.ascii_fold(e.get("drug_text") or "the medicine")
            dose = reply.what_of(e).replace(" (not confirmed)", "")
            today = ctx.today.isoformat()
            if e.get("med_change") == "restate":
                opts = [{"id": "today", "label": "changed today"}, {"id": "earlier", "label": "changed earlier"},
                        {"id": "always", "label": f"was always {dose}"[:40]}]
                payload = {"today": {"op": "set", "fields": {"med_change": "change", "confirmed": 1, "date_start": today, "date_end": today}},
                           "earlier": {"op": "set_then_day", "fields": {"med_change": "change"}},
                           "always": {"op": "set", "fields": {"med_change": "restate", "confirmed": 1}}, "x": {"op": "nothing"}}
            else:
                opts = [{"id": "today", "label": "today"}, {"id": "earlier", "label": "earlier"}]
                payload = {"today": {"op": "set", "fields": {"confirmed": 1, "date_start": today, "date_end": today}},
                           "earlier": {"op": "set_then_day", "fields": {}}, "x": {"op": "nothing"}}
            ctx.ask("med_meaning", f"{dose}, got it. which is it?" if e.get("med_change") == "restate" else f"when did {drug} change?",
                    opts, payload, entry_id=eid, entry_rev=e["head_rev"])


def _undo(ctx: Ctx):
    res = record.undo(ctx.conn, ctx.fid, ctx.now, ctx.turn_id)
    if res["result"] == "empty":
        ctx.say(reply.NOTHING_TO_UNDO)
    elif res["result"] == "too_old":
        ctx.say(reply.UNDO_TOO_OLD)
    elif res["result"] == "moved":
        ctx.say("that change was edited since, so i left it. tap fix in the log to change it.")
    else:
        ctx.say(reply.undone(res["restored"], len(res["skipped"]), ctx.today), {"kind": "readback"})


def _remove(ctx: Ctx, it: dict):
    if it.get("all"):
        ctx.say(reply.CLEAR_REFUSED.format(child=ctx.fam["child_name"].lower()))
        return
    targets = record.find_targets(ctx.conn, ctx.fid, it.get("selector") or {}, {}, ctx.today.isoformat(), ctx.now)
    if not targets:
        ctx.say(reply.NO_TARGET)
        return
    if len(targets) == 1:
        e = targets[0]
        ctx.cs.retract(e["entry_id"], e["head_rev"])
        ctx.say(f"removed from the log: {reply.day_of(e, ctx.today)}, {reply.line(e, ctx.today)}. your text is kept. text undo to bring it back.",
                {"kind": "readback"})
        return
    targets = targets[:3]
    lines = "\n".join(f"- {reply.line(e, ctx.today, with_day=True)}" for e in targets)
    if not (it.get("selector") or {}):
        ctx.ask("remove_confirm", f"remove these {len(targets)}?\n{lines}",
                [{"id": "y", "label": "yes, remove them"}, {"id": "n", "label": "no"}],
                {"y": {"op": "retract_many", "entries": [[e["entry_id"], e["head_rev"]] for e in targets]},
                 "n": {"op": "nothing"}, "x": {"op": "nothing"}})
        return
    opts = [{"id": str(e["entry_id"]), "label": reply.line(e, ctx.today, with_day=True)[:60]} for e in targets]
    payload = {str(e["entry_id"]): {"op": "retract_many", "entries": [[e["entry_id"], e["head_rev"]]]} for e in targets}
    payload["x"] = {"op": "nothing"}
    ctx.ask("target", "which one should i remove?", opts, payload)


def _changes_for(target: dict, changes: dict) -> dict:
    out: dict = {}
    if "kind" in changes:
        out["kind"] = changes["kind"]
        out["note_reason"] = None
        if changes["kind"] in {"seizure", "fall"} and target.get("count_min") is None and target["kind"] not in {"seizure", "fall"}:
            out.update({"count_min": 1, "count_max": 1})
    if changes.get("certainty"):
        out["certainty"] = changes["certainty"]
    if "count" in changes:
        out.update(changes["count"])
    elif changes.get("count_one") and target.get("count_min") == 0:
        out.update({"count_min": 1, "count_max": 1, "count_text": None})
    if target.get("count_min") == 0 and (out.get("count_min") or 0) > 0:
        out["scope"] = None  # no longer a zero
    if "duration" in changes:
        out.update(changes["duration"])
    if "time" in changes:
        out.update(changes["time"])
        if "date_start" in changes["time"] and not changes["time"].get("part") and not changes["time"].get("time_local"):
            out.setdefault("part", target.get("part"))
            out.setdefault("time_local", target.get("time_local"))
            if target.get("part") or target.get("time_local"):
                out["precision"] = target.get("precision")
        if "precision" not in out:
            out["precision"] = "minute" if out.get("time_local") else ("part_of_day" if out.get("part") else target.get("precision"))
    return out


def _correct(ctx: Ctx, it: dict):
    changes = it.get("changes") or {}
    if not changes:
        ctx.say(reply.NO_CHANGE)
        return
    targets = record.find_targets(ctx.conn, ctx.fid, it.get("selector") or {}, changes, ctx.today.isoformat(), ctx.now)
    if not targets:
        ctx.say(reply.NO_TARGET)
        return
    def cited(t: dict) -> dict:
        ch = _changes_for(t, changes)
        ch["sources"] = (t.get("sources") or []) + (it.get("sources") or [])  # the fix cites the text that made it
        return ch

    if len(targets) == 1:
        t = targets[0]
        before = t
        ctx.cs.revise(t["entry_id"], t["head_rev"], cited(t))
        after = record.current(ctx.conn, t["entry_id"])
        ctx.saved.append(t["entry_id"])
        ctx.say(reply.fixed(before, after, ctx.today), {"kind": "readback", "cards": [ctx.card(t["entry_id"])]})
        return
    targets = targets[:3]
    opts = [{"id": str(t["entry_id"]), "label": reply.line(t, ctx.today, with_day=True)[:60]} for t in targets]
    payload = {str(t["entry_id"]): {"op": "revise", "entry": t["entry_id"], "rev": t["head_rev"], "changes": cited(t)}
               for t in targets}
    payload["x"] = {"op": "nothing"}
    ctx.ask("target", "which one should i change?", opts, payload)


def _recall(ctx: Ctx, it: dict):
    d0 = date.fromisoformat(it["date_start"]) if it.get("date_start") else ctx.today
    d1 = date.fromisoformat(it["date_end"]) if it.get("date_end") else d0
    kinds = [it["kind"]] if it.get("kind") else None
    if kinds == ["seizure"] and re.search(r"\bhow\s+many\b", it["text"], re.I):
        from . import onepager
        seiz = record.active_entries(ctx.conn, ctx.fid, ["seizure"])
        days = onepager.dates_between(d0, d1)
        states = onepager.day_states(seiz, days)
        info = sum(1 for d in days if states[d] != "no_info")
        span = reply.describe_day(d0, ctx.today) if d0 == d1 else f"{reply.day_of({'date_start': d0.isoformat(), 'date_end': d1.isoformat()}, ctx.today)}"
        tt = onepager.tally_text(onepager.tally(seiz, d0, d1))
        ctx.say(f"{span}: {tt} seizure{'' if tt == '1' else 's'} reported. "
                f"seizure info on {info} of {len(days)} days. days with no texts aren't counted as zero.")
        return
    entries = record.active_entries(ctx.conn, ctx.fid, kinds, d0.isoformat(), d1.isoformat())
    entries = [e for e in entries if e["kind"] != "doctor_question"]
    entries.sort(key=lambda e: (e["date_start"] or "", e.get("time_local") or "", e["entry_id"]))
    ctx.say(reply.recall(entries, d0, d1, ctx.today))


def _onepager(ctx: Ctx, it: dict):
    from . import onepager
    import secrets
    visit = it.get("visit_date")
    if visit:
        ctx.conn.execute("UPDATE families SET visit_date=?, visit_text=? WHERE id=?", (visit, it.get("visit_text"), ctx.fid))
    fam = ctx.conn.execute("SELECT * FROM families WHERE id=?", (ctx.fid,)).fetchone()
    token = secrets.token_urlsafe(9)
    ctx.conn.execute("INSERT INTO onepagers (token, family_id, visit_date, visit_text, window_days, source_message_id, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (token, ctx.fid, fam["visit_date"], it.get("visit_text"), 28, it["m"], iso(ctx.now)))
    page = onepager.build(ctx.conn, fam, ctx.now)
    ctx.say(onepager.reply_line(page), {"kind": "onepager"})


def _set_visit(ctx: Ctx, it: dict):
    """"his appointment is jan 5": the next visit date, read forward. No entry is filed."""
    ctx.conn.execute("UPDATE families SET visit_date=?, visit_text=? WHERE id=?", (it["visit_date"], it.get("visit_text"), ctx.fid))
    ctx.say(reply.visit_set(date.fromisoformat(it["visit_date"]), it.get("time_local")), {"kind": "visit"})


# ------------------------------------------------------------------- edits

EDITABLE_KINDS = {"seizure", "fall", "sleep", "food", "mood_behavior", "illness", "note", "doctor_question", "dose_event", "med"}
_DURATION_KEYS = ("duration_s", "duration_max_s", "duration_bound", "duration_approx", "duration_text")


def _length_fields(value) -> dict | None:
    """Her typed length ("about 2 min") in the same shape the reader stores; empty clears it; None if unreadable."""
    from .quantities import find_durations, parse_duration
    if value is not None and not isinstance(value, str):
        return None
    text = str(value or "").strip()
    if not text:
        return {"duration_s": None, "duration_max_s": None, "duration_bound": None, "duration_approx": 0, "duration_text": None}
    if len(text) > 60 or text.startswith("-"):
        return None
    dur = parse_duration(text)
    if dur is None or dur.vague or (dur.seconds is None and dur.max_seconds is None):
        return None
    # one length and nothing else: "2 min, no wait, 10 min" or "10 min ago" would store words the number does not match
    rest = text.lower().replace((dur.text or "").lower(), " ", 1)
    if len(find_durations(text)) != 1 or not re.fullmatch(
            r"\s*(?:about|around|roughly|approx(?:imately)?|maybe|almost|nearly|just|under|over|less\s+than|more\s+than|at\s+least|~|<|>)?\s*",
            rest):
        return None
    return {"duration_s": None if dur.bound else dur.seconds,
            "duration_max_s": dur.seconds if dur.bound == "max" else dur.max_seconds, "duration_bound": dur.bound,
            "duration_approx": 1 if dur.approx else 0, "duration_text": text}


def _time_fields(value, boundary: int) -> dict | None:
    """'HH:MM' from the time picker: clock time plus the part of day the reader would give that hour."""
    from .timeparse import _part_of_hour
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(value or "").strip())
    if not m:
        return None
    h = int(m.group(1))
    part = _part_of_hour(h)
    if h < boundary and part in {"morning", "early_morning"}:
        part = "night"  # same rule as timeparse.resolve: before the day boundary is the middle of the night
    return {"time_local": m.group(0), "part": part, "precision": "minute"}


def apply_edit(db: DB, fam, entry_id: int, rev: int, action: str, value=None) -> dict:
    """A tap in the Log tab or on a card. Writes an 'edit' changeset and a line in the thread."""
    now = clock.now()
    with db.tx() as conn:
        today, _ = effective_day(now, fam["tz"], fam["day_boundary"])
        before = record.current(conn, entry_id)
        if before is None or before["family_id"] != fam["id"]:
            return {"ok": False, "error": "not_found"}
        if before["head_rev"] != rev:
            return {"ok": False, "error": "moved", "rev": before["head_rev"]}
        hand = None  # length/time: checked before a changeset exists, so a refusal leaves nothing behind
        if action == "length":
            if before["kind"] != "seizure":
                return {"ok": False, "error": "not_seizure"}
            if before.get("count_min") == 0:
                return {"ok": False, "error": "not_seizure"}
            hand = _length_fields(value)
            if hand is None:
                return {"ok": False, "error": "bad_length"}
        elif action == "time":
            if not before.get("date_start"):
                return {"ok": False, "error": "undated"}
            hand = _time_fields(value, fam["day_boundary"])
            if hand is None:
                return {"ok": False, "error": "bad_time"}
        cs = Changeset(conn, fam["id"], "edit", now)
        if action == "remove":
            cs.retract(entry_id, rev)
        elif action == "restore":
            cs.revise(entry_id, rev, {"status": "active"})
        elif action == "kind" and value in EDITABLE_KINDS:
            ch = {"kind": value, "note_reason": None}
            if value in {"seizure", "fall"} and before.get("count_min") is None:
                ch.update({"count_min": 1, "count_max": 1})
            cs.revise(entry_id, rev, ch)
        elif action == "day":
            if value:
                d = date.fromisoformat(value)
                if d > today:
                    return {"ok": False, "error": "future"}
                prec = "minute" if before.get("time_local") else ("part_of_day" if before.get("part") else "day")
                cs.revise(entry_id, rev, {"date_start": value, "date_end": value, "precision": prec})
            else:
                cs.revise(entry_id, rev, {"date_start": None, "date_end": None, "precision": "undated"})
        elif action == "part":
            cs.revise(entry_id, rev, {"part": value or None, "time_local": None,
                                      "precision": "part_of_day" if value else ("day" if before.get("date_start") else "undated")})
        elif action == "count":
            n = int(value)
            if not 0 <= n <= 50:
                return {"ok": False, "error": "range"}
            cs.revise(entry_id, rev, {"count_min": n, "count_max": n, "count_text": None})
        elif hand is not None:
            cs.revise(entry_id, rev, hand)
        elif action == "confirm":
            cs.revise(entry_id, rev, {"certainty": "sure", "confirmed": 1})
        else:
            conn.execute("DELETE FROM changesets WHERE id=?", (cs.id,))
            return {"ok": False, "error": "bad_action"}
        after = record.current(conn, entry_id)
        cs.finish(f"edit {reply.line(after, today)}")
        record.supersede_for_entries(conn, fam["id"], [entry_id], now)
        text = reply.fixed(before, after, today)
        n = conn.execute("SELECT count(*) FROM messages WHERE family_id=? AND direction='out'", (fam["id"],)).fetchone()[0]
        conn.execute("INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, meta) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", (fam["id"], "out", f"edit-{cs.id}-{n}", text, text, iso(now), iso(now), "server",
                                                    j({"kind": "edit", "cards": [{"entry": entry_id, "rev": after["head_rev"],
                                                                                  "line": reply.line(after, today),
                                                                                  "day": reply.day_of(after, today),
                                                                                  "kind": after["kind"], "status": after["status"]}]})))
        return {"ok": True, "rev": after["head_rev"], "text": text}
