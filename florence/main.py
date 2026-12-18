"""Routes. One process, one writer, one worker thread."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import ingest, onepager, record, reply
from .db import DB, clock, unj
from .reader import get_model
from .timeparse import effective_day
from .turns import apply_edit

HERE = Path(__file__).resolve().parent
env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]))
STATE: dict = {}


def db() -> DB:
    return STATE["db"]


def _claim_worker(path: str):
    """One turn processor per database. A second server process on the same file refuses to start
    instead of racing the first (reloaders and multiple workers would otherwise both process turns)."""
    if path == ":memory:":
        return None
    import fcntl
    fh = open(path + ".worker.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise RuntimeError(f"another Florence process is already running on {path}; stop it first")
    return fh


@asynccontextmanager
async def lifespan(app: FastAPI):
    if STATE.get("worker") is not None:
        raise RuntimeError("Florence's turn worker is already running in this process")
    d = DB()
    STATE["lockfile"] = _claim_worker(d.path)
    STATE["db"] = d
    ingest.recover(d)
    get_model()
    w = ingest.Worker(d)
    w.start()
    STATE["worker"] = w
    yield
    w.stop()
    w.join(timeout=2)
    STATE["worker"] = None
    if STATE.get("lockfile"):
        STATE["lockfile"].close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.middleware("http")
async def headers(request: Request, call_next):
    resp: Response = await call_next(request)
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    if request.url.path.startswith(("/api/", "/f/", "/p/")):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


def render(name: str, **ctx) -> HTMLResponse:
    return HTMLResponse(env.get_template(name).render(**ctx))


def not_found() -> JSONResponse:
    return JSONResponse({"error": "not_found"}, status_code=404)


@app.exception_handler(OverflowError)
async def _number_too_big(request: Request, exc: OverflowError) -> JSONResponse:
    """An id too large for SQLite names nothing: 404, never a 500."""
    return not_found()


# ------------------------------------------------------------------- pages

@app.get("/", response_class=HTMLResponse)
def home():
    return render("start.html")


@app.post("/start")
async def start(request: Request):
    form = parse_qs((await request.body()).decode("utf-8", "replace")[:2000])
    tz = (form.get("tz") or ["America/New_York"])[0]
    seed = (form.get("seed") or ["yes"])[0]
    f = ingest.new_family(db(), tz[:64], greet=(seed != "yes"))
    if seed == "yes":
        from .seed import seed_family
        seed_family(db(), f["id"])
    return RedirectResponse(f"/f/{f['token']}", status_code=303)


@app.get("/f/{token}", response_class=HTMLResponse)
def app_page(token: str):
    fam = ingest.family_by_token(db(), token)
    if fam is None:
        return HTMLResponse("<!doctype html><title>Not found</title><p>This link doesn't open a log.</p>", status_code=404)
    return render("app.html", token=token, child=fam["child_name"], parent=fam["parent_name"])


WINDOWS = (28, 91)  # 4 weeks, or 13 weeks for visits three months apart


def _window(days: int) -> int:
    return days if days in WINDOWS else WINDOWS[0]


@app.get("/p/{share}", response_class=HTMLResponse)
def shared_page(share: str, days: int = 28):
    fam = db().q1("SELECT * FROM families WHERE share_token=?", (share,)) if share and len(share) <= 64 else None
    if fam is None:
        return HTMLResponse("<!doctype html><title>Not found</title><p>Not found.</p>", status_code=404)
    with db().lock:
        page = onepager.build(db().conn, fam, clock.now(), window_days=_window(days))
    return render("shared.html", p=page)


@app.get("/sw.js")
def sw():
    return FileResponse(HERE / "static" / "sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({"name": "Florence", "short_name": "Florence", "display": "standalone", "start_url": "/",
                         "background_color": "#f0f4f8", "theme_color": "#f0f4f8"})


# --------------------------------------------------------------------- api

def _fam(token: str):
    return ingest.family_by_token(db(), token)


@app.get("/api/f/{token}/thread")
def thread(token: str, after: int = 0):
    fam = _fam(token)
    if fam is None:
        return not_found()
    rows = db().q("SELECT id, direction, client_id, body, received_at, composed_at, answer_to, option_id, meta FROM messages "
                  "WHERE family_id=? AND id>? ORDER BY id LIMIT 500", (fam["id"], after))
    oq = db().q1("SELECT id FROM pending_questions WHERE family_id=? AND status='open'", (fam["id"],))
    model = get_model()
    return {"messages": [{"id": r["id"], "dir": r["direction"], "client_id": r["client_id"], "body": r["body"],
                          "at": r["received_at"], "meta": unj(r["meta"], {})} for r in rows],
            "open_question": oq["id"] if oq else None, "busy": ingest.busy(db(), fam["id"]),
            "reader": "model" if model else "rules"}


@app.post("/api/f/{token}/messages")
async def post_message(token: str, request: Request):
    fam = _fam(token)
    if fam is None:
        return not_found()
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "bad_json"}, status_code=400)
    if not isinstance(data, dict):
        return JSONResponse({"error": "bad_json"}, status_code=400)
    try:
        answer_to = int(data["answer_to"]) if data.get("answer_to") is not None else None
        if answer_to is not None and not 0 < answer_to < 2 ** 62:
            raise ValueError("answer_to out of range")  # SQLite holds 64-bit integers; a bigger one was a 500
        res = ingest.ingest(db(), fam, str(data.get("client_id") or ""), data.get("body") if isinstance(data.get("body"), str) else None,
                            composed_at=data.get("composed_at") if isinstance(data.get("composed_at"), str) else None,
                            answer_to=answer_to, option_id=str(data["option_id"])[:40] if data.get("option_id") else None)
    except ingest.Refused as r:
        return JSONResponse({"error": r.code}, status_code=r.status)
    except (ValueError, TypeError, OverflowError):
        return JSONResponse({"error": "bad_request"}, status_code=400)
    return res


def _entry_json(e: dict, today: date) -> dict:
    return {"id": e["entry_id"], "rev": e["head_rev"], "kind": e["kind"], "status": e["status"], "line": reply.line(e, today),
            "day": reply.day_of(e, today), "date": e["date_start"], "part": e.get("part"), "words": e.get("words"),
            "certainty": e.get("certainty"), "note_reason": e.get("note_reason"), "confirmed": e.get("confirmed"),
            "count": e.get("count_min"), "length": e.get("duration_text"), "time": e.get("time_local"), "sources": [{"text": s.get("text")} for s in e.get("sources") or []]}


@app.get("/api/f/{token}/log")
def log(token: str):
    fam = _fam(token)
    if fam is None:
        return not_found()
    with db().lock:
        today, _ = effective_day(clock.now(), fam["tz"], fam["day_boundary"])
        es = record.active_entries(db().conn, fam["id"])
    days: dict[str, list] = {}
    undated = []
    for e in es:
        if e["precision"] == "undated":
            undated.append(_entry_json(e, today))
        else:
            days.setdefault(e["date_start"], []).append(_entry_json(e, today))
    out = [{"date": d, "label": reply.day_of({"date_start": d, "date_end": d}, today), "entries": v}
           for d, v in sorted(days.items(), reverse=True)]
    return {"today": today.isoformat(), "days": out, "undated": undated}


@app.get("/api/f/{token}/entries/{entry_id}")
def entry(token: str, entry_id: int):
    fam = _fam(token)
    if fam is None:
        return not_found()
    with db().lock:
        cur = record.current(db().conn, entry_id)
        if cur is None or cur["family_id"] != fam["id"]:
            return not_found()
        today, _ = effective_day(clock.now(), fam["tz"], fam["day_boundary"])
        hist = record.history(db().conn, entry_id)
    return {"entry": _entry_json(cur, today),
            "history": [{"rev": h["rev"], "line": reply.line(h, today), "day": reply.day_of(h, today), "status": h["status"],
                         "how": h.get("cs_kind"), "at": h["created_at"]} for h in hist]}


@app.post("/api/f/{token}/entries/{entry_id}/edit")
async def edit(token: str, entry_id: int, request: Request):
    fam = _fam(token)
    if fam is None:
        return not_found()
    try:
        data = await request.json()
        res = apply_edit(db(), fam, entry_id, int(data["rev"]), str(data["action"]), data.get("value"))
    except (ValueError, TypeError, KeyError):
        return JSONResponse({"error": "bad_request"}, status_code=400)
    if not res["ok"]:
        return JSONResponse(res, status_code=409 if res["error"] == "moved" else 400)
    return res


@app.get("/api/f/{token}/onepager", response_class=HTMLResponse)
def onepager_fragment(token: str, days: int = 28):
    fam = _fam(token)
    if fam is None:
        return not_found()
    w = _window(days)
    with db().lock:
        page = onepager.build(db().conn, fam, clock.now(), window_days=w)
    share = f"/p/{fam['share_token']}" + (f"?days={w}" if w != WINDOWS[0] else "")
    html = env.get_template("onepager.html").render(p=page, share=share, app=True)
    return HTMLResponse(html)


CSV_COLUMNS = ["date", "end date", "time", "part of day", "kind", "count", "count up to", "length", "sure",
               "counted", "why not counted", "her words", "texts"]


def _cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # a spreadsheet must not run her text as a formula


@app.get("/api/f/{token}/export.csv")
def export_csv(token: str):
    import csv
    import io
    fam = _fam(token)
    if fam is None:
        return not_found()
    with db().lock:
        es = record.active_entries(db().conn, fam["id"])
    es.sort(key=lambda e: (e.get("date_start") or "9999", e.get("time_local") or "", e["entry_id"]))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLUMNS)
    for e in es:
        w.writerow([_cell(x) for x in (
            e.get("date_start") or "", e.get("date_end") if e.get("date_end") != e.get("date_start") else "",
            e.get("time_local"), e.get("part"), e["kind"], e.get("count_min"),
            e.get("count_max") if e.get("count_max") != e.get("count_min") else "", e.get("duration_text"),
            "no" if e.get("certainty") == "unsure" else "yes", "no" if e.get("note_reason") else "yes",
            e.get("note_reason"), e.get("words"), " | ".join(s.get("text", "") for s in e.get("sources") or []))])
    name = "".join(c for c in (fam["child_name"] or "log").lower() if c.isalnum()) or "log"
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}-log.csv"'})


def run():
    import uvicorn
    host = os.environ.get("FLORENCE_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Florence is running: http://{host if host != '0.0.0.0' else 'localhost'}:{port}")
    uvicorn.run(app, host=host, port=port, access_log=False, log_level="warning")
