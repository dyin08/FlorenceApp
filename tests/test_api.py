"""The HTTP surface: idempotent texts, refusals, escaping, and what the shared page leaves out."""
import time

import pytest
from fastapi.testclient import TestClient

from florence import ingest, reader


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FLORENCE_DB", str(tmp_path / "api.db"))
    reader.set_model(None)
    from florence.main import STATE, app
    with TestClient(app) as c:
        r = c.post("/start", data={"tz": "America/New_York", "seed": "no"}, follow_redirects=False)
        assert r.status_code == 303
        c.token = r.headers["location"].rsplit("/", 1)[1]
        c.db = STATE["db"]
        yield c


def send(c, cid, body, **kw):
    return c.post(f"/api/f/{c.token}/messages", json={"client_id": cid, "body": body, **kw})


def settle(c):
    ingest.flush(c.db)
    for _ in range(40):
        if not c.get(f"/api/f/{c.token}/thread").json()["busy"]:
            return
        time.sleep(0.05)


def test_thread_starts_with_hello(client):
    msgs = client.get(f"/api/f/{client.token}/thread").json()["messages"]
    assert msgs[0]["body"].startswith("hi dana, i'm florence")


def test_same_client_id_is_one_text(client):
    a = send(client, "abc", "seizure at lunch").json()
    b = send(client, "abc", "seizure at lunch").json()
    assert a["id"] == b["id"] and b["duplicate"]
    assert send(client, "abc", "something else").status_code == 409


def test_refusals(client):
    assert send(client, "e1", "   ").status_code == 400
    assert send(client, "e2", "x" * 9000).status_code == 413
    assert send(client, "e3", "x", answer_to=10 ** 30).status_code == 400
    assert send(client, "e4", "x", answer_to=-5).status_code == 400
    assert send(client, "e5", "x", answer_to="nope").status_code == 400
    assert client.get("/api/f/not-a-token/thread").status_code == 404
    assert client.get("/f/not-a-token").status_code == 404


def test_markup_is_escaped_everywhere(client):
    send(client, "x1", "<img src=x onerror=alert(1)> seizure at lunch")
    settle(client)
    page = client.get(f"/api/f/{client.token}/onepager").text
    assert "<img" not in page and "&lt;img" in page


def test_shared_page_shows_only_the_supporting_clause(client):
    send(client, "p1", "seizure at lunch about 2 min. my husband and i are fighting again")
    settle(client)
    share = client.get(f"/api/f/{client.token}/onepager").text.split('data-share="')[1].split('"')[0]
    r = client.get(share)
    assert r.status_code == 200
    assert "husband" not in r.text
    assert "seizure at lunch about 2 min" in r.text
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]
    assert "<title>Visit summary</title>" in r.text


def test_edit_with_a_stale_revision_is_409(client):
    send(client, "s1", "seizure at dinner")
    settle(client)
    log = client.get(f"/api/f/{client.token}/log").json()
    e = log["days"][0]["entries"][0]
    url = f"/api/f/{client.token}/entries/{e['id']}/edit"
    assert client.post(url, json={"rev": e["rev"], "action": "kind", "value": "fall"}).status_code == 200
    assert client.post(url, json={"rev": e["rev"], "action": "remove"}).status_code == 409


def test_crash_after_reading_replays_the_same_turn(client):
    send(client, "r1", "seizure at breakfast")
    ingest.gather(client.db, force=True)
    with client.db.tx() as conn:
        conn.execute("UPDATE turns SET state='processing'")
    assert ingest.recover(client.db) >= 1
    settle(client)
    log = client.get(f"/api/f/{client.token}/log").json()
    assert sum(len(d["entries"]) for d in log["days"]) == 1


def test_csv_export_has_her_words_and_runs_no_formulas(client):
    send(client, "x1", "2 seizures at lunch, about a minute each")
    send(client, "x2", "=HYPERLINK(\"x\") he slept badly")
    settle(client)
    r = client.get(f"/api/f/{client.token}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    import csv
    import io
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == "date" and "her words" in rows[0]
    seizure = [row for row in rows[1:] if row[4] == "seizure"]
    assert seizure and seizure[0][5] == "2"
    assert all(not cell.startswith("=") for row in rows for cell in row)
    assert client.get("/api/f/nope/export.csv").status_code == 404


def test_visit_window_is_4_or_13_weeks(client):
    four = client.get(f"/api/f/{client.token}/onepager").text
    thirteen = client.get(f"/api/f/{client.token}/onepager?days=91").text
    odd = client.get(f"/api/f/{client.token}/onepager?days=5000").text
    assert "of 28</strong> days" in four and "of 91</strong> days" in thirteen and "of 28</strong> days" in odd
    assert four.count('class="op-week"') == 1  # a new log: weeks before the first text are left off, not drawn as zeros
    assert "?days=91" in thirteen.split('data-share="')[1].split('"')[0]


def test_id_too_big_for_the_database_is_404_not_500(client):
    big = "99999999999999999999"
    assert client.get(f"/api/f/{client.token}/entries/{big}").status_code == 404
    assert client.post(f"/api/f/{client.token}/entries/{big}/edit", json={"rev": 1, "action": "x"}).status_code in (400, 404)
    assert client.get(f"/api/f/{client.token}/thread?after={big}").status_code in (200, 404)
