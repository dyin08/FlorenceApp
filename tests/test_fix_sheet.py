"""The "Fix this entry" sheet: hand corrections to a seizure's length and clock time."""
import time

import pytest
from fastapi.testclient import TestClient

from florence import ingest, reader


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FLORENCE_DB", str(tmp_path / "fix.db"))
    reader.set_model(None)
    from florence.main import STATE, app
    with TestClient(app) as c:
        r = c.post("/start", data={"tz": "America/New_York", "seed": "no"}, follow_redirects=False)
        assert r.status_code == 303
        c.token = r.headers["location"].rsplit("/", 1)[1]
        c.db = STATE["db"]
        yield c


def _entry(c, text, kind):
    c.post(f"/api/f/{c.token}/messages", json={"client_id": text[:20], "body": text})
    ingest.flush(c.db)
    for _ in range(40):
        if not c.get(f"/api/f/{c.token}/thread").json()["busy"]:
            break
        time.sleep(0.05)
    log = c.get(f"/api/f/{c.token}/log").json()
    es = [e for d in log["days"] for e in d["entries"]] + log["undated"]
    return next(e for e in es if e["kind"] == kind)


def _get(c, eid):
    return c.get(f"/api/f/{c.token}/entries/{eid}").json()


def _edit(c, e, action, value, rev=None):
    return c.post(f"/api/f/{c.token}/entries/{e['id']}/edit",
                  json={"rev": e["rev"] if rev is None else rev, "action": action, "value": value})


def _row(c, eid):
    from florence import record
    return record.current(c.db.conn, eid)


def test_length_edit_stores_text_and_seconds(client):
    e = _entry(client, "seizure at dinner", "seizure")
    r = _edit(client, e, "length", "about 40 sec")
    assert r.status_code == 200 and r.json()["rev"] > e["rev"]
    row = _row(client, e["id"])
    assert row["duration_text"] == "about 40 sec" and row["duration_s"] == 40 and row["duration_approx"] == 1
    data = _get(client, e["id"])
    assert data["entry"]["length"] == "about 40 sec"
    assert data["history"][0]["how"] == "edit" or any(h["how"] == "edit" for h in data["history"])
    assert len(data["history"]) >= 2


def test_unreadable_length_is_400_and_changes_nothing(client):
    e = _entry(client, "seizure at dinner about 2 min", "seizure")
    before = _row(client, e["id"])
    for bad in ("banana", "a while", "x" * 80):
        r = _edit(client, e, "length", bad)
        assert r.status_code == 400 and r.json()["error"] == "bad_length"
    after = _row(client, e["id"])
    assert after["head_rev"] == before["head_rev"] and after["duration_s"] == before["duration_s"] == 120


def test_empty_length_clears_it(client):
    e = _entry(client, "seizure at dinner about 2 min", "seizure")
    assert _edit(client, e, "length", "").status_code == 200
    row = _row(client, e["id"])
    assert row["duration_text"] is None and row["duration_s"] is None and row["duration_max_s"] is None
    assert _get(client, e["id"])["entry"]["length"] is None


def test_time_edit_sets_clock_and_matching_part(client):
    e = _entry(client, "seizure at dinner", "seizure")
    r = _edit(client, e, "time", "14:05")
    assert r.status_code == 200
    row = _row(client, e["id"])
    assert row["time_local"] == "14:05" and row["part"] == "afternoon" and row["precision"] == "minute"
    j = _get(client, e["id"])["entry"]
    assert j["time"] == "14:05" and j["part"] == "afternoon"
    e2 = _get(client, e["id"])["entry"]
    assert _edit(client, e2, "time", "02:30").status_code == 200
    assert _row(client, e["id"])["part"] == "night"


def test_malformed_time_is_400(client):
    e = _entry(client, "seizure at dinner", "seizure")
    for bad in ("25:00", "7pm", "", "12:5", None):
        r = _edit(client, e, "time", bad)
        assert r.status_code == 400
    assert _row(client, e["id"])["head_rev"] == e["rev"]


def test_stale_rev_is_409(client):
    e = _entry(client, "seizure at dinner", "seizure")
    assert _edit(client, e, "length", "2 min").status_code == 200
    assert _edit(client, e, "length", "3 min").status_code == 409
    assert _edit(client, e, "time", "10:00").status_code == 409


def test_entry_json_exposes_length_and_time(client):
    e = _entry(client, "seizure at 7:15pm about 2 min", "seizure")
    j = _get(client, e["id"])["entry"]
    assert j["length"] == "about 2 min" or "2 min" in (j["length"] or "")
    assert j["time"] == "19:15"


def test_length_on_non_seizure_is_refused(client):
    e = _entry(client, "he fell off the couch at lunch", "fall")
    r = _edit(client, e, "length", "2 min")
    assert r.status_code == 400
    assert _row(client, e["id"])["head_rev"] == e["rev"]


def test_hand_edit_of_length_sends_no_alert(client):
    e = _entry(client, "seizure at dinner", "seizure")
    n0 = len(client.get(f"/api/f/{client.token}/thread").json()["messages"])
    r = _edit(client, e, "length", "6 min")
    assert r.status_code == 200
    msgs = client.get(f"/api/f/{client.token}/thread").json()["messages"]
    new = msgs[n0:]
    assert len(new) == 1 and "911" not in (new[0].get("body") or "")
    assert client.get(f"/api/f/{client.token}/onepager").status_code == 200


def test_a_hand_length_is_one_plain_length_or_nothing():
    from florence.turns import _length_fields
    for bad in ("2 min, no wait, 10 min", "10 min ago", "1e9 min", "-2 min", ["2 min"], 5):
        assert _length_fields(bad) is None, bad
    assert _length_fields("about 2 min")["duration_s"] == 120
    assert _length_fields("under a minute")["duration_bound"] == "max"
    assert _length_fields("5 min 30 sec")["duration_s"] == 330
