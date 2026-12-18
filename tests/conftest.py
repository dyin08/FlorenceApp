import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from florence import ingest, reader  # noqa: E402
from florence.db import DB  # noqa: E402

TZ = "America/Los_Angeles"
T0 = datetime(2026, 12, 17, 21, 0, tzinfo=ZoneInfo(TZ))  # Thu Dec 17, 9pm


class Chat:
    """Texts in, replies out, on a clock the test controls."""

    def __init__(self, db: DB, now: datetime = T0):
        self.db, self.now = db, now
        f = ingest.new_family(db, TZ, now=now)
        self.fid = f["id"]
        self.token = f["token"]
        self.n = 0

    @property
    def fam(self):
        return self.db.q1("SELECT * FROM families WHERE id=?", (self.fid,))

    def say(self, text: str, minutes: int = 1, **kw) -> list[str]:
        self.now += timedelta(minutes=minutes)
        self.n += 1
        r = ingest.ingest(self.db, self.fam, f"c{self.n}", text, now=self.now, anchor_override=self.now, **kw)
        ingest.flush(self.db, self.fid, now=self.now)
        return [m["body"] for m in self.db.q("SELECT body FROM messages WHERE family_id=? AND direction='out' AND id>? ORDER BY id",
                                             (self.fid, r["id"]))]

    def entries(self, kind: str | None = None) -> list[dict]:
        from florence import record
        es = record.active_entries(self.db.conn, self.fid, [kind] if kind else None)
        return es

    def open_q(self):
        return self.db.q1("SELECT * FROM pending_questions WHERE family_id=? AND status='open'", (self.fid,))


@pytest.fixture
def db(tmp_path):
    d = DB(str(tmp_path / "t.db"))
    yield d
    d.close()


@pytest.fixture(params=["rules", "model"])
def chat(request, db):
    if request.param == "rules":
        reader.set_model(None)
    else:
        reader.set_model(None)
        reader._model_tried = False  # noqa: SLF001
        if reader.get_model() is None:
            pytest.skip("model file not built")
    yield Chat(db)
    reader.set_model(None)


@pytest.fixture
def rules_chat(db):
    reader.set_model(None)
    return Chat(db)
