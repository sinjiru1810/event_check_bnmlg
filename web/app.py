"""
web/app.py

Web UI lokal buat login + monitoring session BINUS Maya.

Jalankan:
    python web/app.py
    # atau
    uvicorn web.app:app --port 8000

Endpoint:
    GET  /                      dashboard (status session)
    GET  /login                 halaman login
    GET  /api/status            status session (cepat, baca file)
    POST /api/login/start       jalankan auth/login.py di background
    GET  /api/login/log         tail log proses login (buat live progress)
    POST /api/session/refresh   verifikasi + refresh cookie via headless
    POST /api/logout            hapus session tersimpan

Catatan keamanan:
    UI ini TIDAK menerima password. Password cuma diketik di halaman resmi
    Microsoft, di jendela browser yang dibuka oleh auth/login.py.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import date as _date
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WEB = Path(__file__).resolve().parent
AUTH_DIR = ROOT / ".auth"
STATE_PATH = AUTH_DIR / "state.json"
COOKIES_PATH = AUTH_DIR / "cookies.json"
LOGIN_LOG = AUTH_DIR / "login.log"

app = FastAPI(title="BINUS Maya - Login")
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

_proc: subprocess.Popen | None = None
_lock = threading.Lock()

ROOMS_CACHE_TTL = 300  # detik; jangan hammer server kampus
_rooms_cache: dict[tuple[str, str], tuple[float, dict]] = {}


# --------------------------------------------------------------------------- #
# status
# --------------------------------------------------------------------------- #
def _state_summary() -> dict:
    summary = {
        "has_state": STATE_PATH.exists(),
        "cookie_count": 0,
        "expires_at": None,
        "updated_at": None,
    }
    if not summary["has_state"]:
        return summary

    summary["updated_at"] = STATE_PATH.stat().st_mtime
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        cookies = data.get("cookies", [])
        summary["cookie_count"] = len(cookies)
        expiries = [
            c["expires"]
            for c in cookies
            if "binus" in c.get("domain", "")
            and isinstance(c.get("expires"), (int, float))
            and c["expires"] > 0
        ]
        if expiries:
            summary["expires_at"] = min(expiries)
    except Exception:
        pass
    return summary


def _is_running() -> bool:
    return _proc is not None and _proc.poll() is None


def _status() -> dict:
    payload = _state_summary()
    payload["running"] = _is_running()
    payload["now"] = time.time()
    return payload


# --------------------------------------------------------------------------- #
# pages
# --------------------------------------------------------------------------- #
@app.get("/")
def dashboard_page() -> FileResponse:
    return FileResponse(WEB / "pages" / "dashboard.html")


@app.get("/login")
def login_page() -> FileResponse:
    return FileResponse(WEB / "pages" / "login.html")


@app.get("/rooms")
def rooms_page() -> FileResponse:
    return FileResponse(WEB / "pages" / "rooms.html")


@app.get("/calendar")
def calendar_page() -> FileResponse:
    return FileResponse(WEB / "pages" / "calendar.html")


# --------------------------------------------------------------------------- #
# api
# --------------------------------------------------------------------------- #
class LoginRequest(BaseModel):
    email: str | None = None


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/status")
def api_status() -> dict:
    return _status()


@app.get("/api/rooms")
def api_rooms(
    day: str | None = None,
    location: str = "MALANG",
    lab_only: bool = False,
):
    """Ambil data peminjaman ruangan/lab (cache 5 menit per tanggal+lokasi)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from scraper.room_booking import SessionExpired, scrape

    selected_day = (day or _date.today().isoformat()).strip()
    try:
        _date.fromisoformat(selected_day)
    except ValueError:
        return JSONResponse(
            status_code=400, content={"error": "Format tanggal harus YYYY-MM-DD."}
        )

    cache_key = (selected_day, location.upper())
    cached = _rooms_cache.get(cache_key)
    fresh = True

    if cached and time.time() - cached[0] < ROOMS_CACHE_TTL:
        result = cached[1]
        fresh = False
    else:
        try:
            result = scrape(selected_day, location.upper())
        except SessionExpired as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except Exception as exc:
            return JSONResponse(
                status_code=502, content={"error": f"Gagal scraping: {exc}"}
            )
        _rooms_cache[cache_key] = (time.time(), result)

    rows = result["lab_peminjaman"] if lab_only else result["peminjaman"]

    return {
        "date": result["date"],
        "location": result["location"],
        "scraped_at": result["scraped_at"],
        "fresh": fresh,
        "counts": {
            "rooms": len(result["rooms"]),
            "lab_rooms": len(result["lab_rooms"]),
            "shifts": len(result["shifts"]),
            "detail": len(result["detail"]),
            "peminjaman": len(result["peminjaman"]),
            "lab_peminjaman": len(result["lab_peminjaman"]),
            "shown": len(rows),
        },
        "locations": result["locations"],
        "lab_rooms": result["lab_rooms"],
        "rows": rows,
    }


# --------------------------------------------------------------------------- #
# calendar
# --------------------------------------------------------------------------- #
def _event_store():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scraper.events import EventStore

    return EventStore()


@app.get("/api/calendar")
def api_calendar(month: str | None = None) -> dict:
    store = _event_store()
    if month and re.fullmatch(r"\d{4}-\d{2}", month.strip()):
        events = store.by_month(month.strip())
    else:
        events = store.all()
    return {"month": month, "count": len(events), "events": events}


@app.get("/api/calendar/export")
def api_calendar_export(data_from: str | None = None):
    """Export semua event ke format distil + simpan ke data/distilled.json."""
    from scraper.events import EventStore, distill_all

    exported = distill_all(_event_store().all(), data_from)
    path = ROOT / "data" / "distilled.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return exported


@app.post("/api/calendar/import")
async def api_calendar_import(request: Request):
    """Terima JSON mentah (dari email) atau array event yang sudah jadi."""
    from scraper.events import parse_payload, parse_structure

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Body harus JSON."})

    source = "import"
    if isinstance(body, dict):
        source = str(body.get("source") or "import")

    try:
        if isinstance(body, dict) and "text" in body:
            events = parse_payload(str(body["text"]), source)
        elif isinstance(body, dict) and "events" in body:
            events = parse_structure(body["events"], source)
        else:
            events = parse_structure(body, source)
    except json.JSONDecodeError as exc:
        return JSONResponse(
            status_code=400, content={"error": f"JSON tidak valid: {exc}"}
        )
    except Exception as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})

    added, total = _event_store().add(events)
    return {"parsed": len(events), "added": added, "total": total}


@app.post("/api/calendar/sync-output")
def api_calendar_sync_output(include_detail: bool = False):
    """Ambil event dari file JSON hasil scrape di folder output/."""
    from scraper.events import from_detail, parse_payload

    output_dir = ROOT / "output"
    events: list[dict] = []
    for path in sorted(output_dir.glob("peminjaman*.json")):
        events.extend(parse_payload(path.read_text(encoding="utf-8"), source="output"))

    if include_detail:
        for path in sorted(output_dir.glob("getDetailRoom*.json")):
            try:
                events.extend(from_detail(json.loads(path.read_text(encoding="utf-8")), source="output"))
            except Exception:
                continue

    added, total = _event_store().add(events)
    return {"files": len(list(output_dir.glob("*.json"))), "parsed": len(events), "added": added, "total": total}


class CalendarSyncRequest(BaseModel):
    start: str
    end: str
    location: str = "MALANG"


@app.post("/api/calendar/sync")
def api_calendar_sync(payload: CalendarSyncRequest):
    """Tarik peminjaman langsung dari BINUS untuk rentang tanggal (maks 7 hari)."""
    from datetime import timedelta

    from scraper.events import EventStore, from_peminjaman
    from scraper.room_booking import SessionExpired, scrape

    try:
        start_day = _date.fromisoformat(payload.start)
        end_day = _date.fromisoformat(payload.end)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "Format tanggal YYYY-MM-DD."})

    if end_day < start_day:
        return JSONResponse(status_code=400, content={"error": "Tanggal akhir sebelum tanggal mulai."})

    number_of_days = (end_day - start_day).days + 1
    if number_of_days > 7:
        return JSONResponse(
            status_code=400, content={"error": "Maksimal 7 hari sekali sinkron."}
        )

    events: list[dict] = []
    for offset in range(number_of_days):
        day = (start_day + timedelta(days=offset)).isoformat()
        try:
            result = scrape(day, payload.location.upper())
        except SessionExpired as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except Exception as exc:
            return JSONResponse(status_code=502, content={"error": f"{day}: {exc}"})
        events.extend(from_peminjaman(result["peminjaman"], day, source="binus"))
        time.sleep(0.3)

    added, total = EventStore().add(events)
    return {"days": number_of_days, "parsed": len(events), "added": added, "total": total}


@app.delete("/api/calendar/events")
def api_calendar_clear() -> dict:
    return {"cleared": _event_store().clear()}


@app.get("/api/calendar/mail/config")
def api_mail_config() -> dict:
    from scraper.mail_reader import public_config

    return public_config()


@app.post("/api/calendar/mail/fetch")
def api_mail_fetch(
    limit: int | None = None,
    mark_seen: bool | None = None,
    mailbox: str | None = None,
):
    """Ambil JSON dari email lalu langsung masuk event store."""
    from scraper.mail_reader import MailError, fetch

    try:
        result = fetch(limit=limit, mark_seen=mark_seen, mailbox=mailbox)
    except MailError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})
    except Exception as exc:
        return JSONResponse(status_code=502, content={"error": str(exc)})

    added, total = _event_store().add(result["events"])
    return {
        "mailbox": result["mailbox"],
        "scanned": result["scanned"],
        "messages": result["messages"],
        "parsed": result["parsed"],
        "added": added,
        "total": total,
    }


@app.post("/api/login/start")
def api_login_start(payload: LoginRequest | None = None) -> dict:
    global _proc

    with _lock:
        if _is_running():
            return {"started": False, "reason": "Login sedang berjalan."}

        AUTH_DIR.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        email = (payload.email or "").strip() if payload else ""
        if email:
            env["BINUS_EMAIL"] = email

        handle = open(LOGIN_LOG, "w", encoding="utf-8")
        _proc = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "auth" / "login.py"), "--timeout", "600"],
            cwd=str(ROOT),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
        handle.close()

    return {"started": True}


@app.get("/api/login/log")
def api_login_log() -> dict:
    text = ""
    if LOGIN_LOG.exists():
        text = LOGIN_LOG.read_text(encoding="utf-8", errors="replace")
    return {
        "log": text[-6000:],
        "running": _is_running(),
        "log_updated_at": LOGIN_LOG.stat().st_mtime if LOGIN_LOG.exists() else None,
        "status": _status(),
    }


@app.post("/api/login/cancel")
def api_login_cancel() -> dict:
    """Hentikan proses login + browser child-nya (Windows: taskkill /T)."""
    global _proc

    with _lock:
        if not _is_running():
            _proc = None
            return {"ok": True, "cancelled": False}

        pid = _proc.pid
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
            )
        else:
            _proc.terminate()
            try:
                _proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _proc.kill()

        _proc = None

    return {"ok": True, "cancelled": True, "status": _status()}


@app.post("/api/session/refresh")
def api_session_refresh() -> dict:
    """Jalankan refresh headless. Blocking ~10-20 detik (threadpool FastAPI)."""
    try:
        result = subprocess.run(
            [sys.executable, "-u", str(ROOT / "auth" / "session.py"), "--cookies"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "Timeout: refresh lebih dari 180 detik."}

    return {
        "ok": result.returncode == 0,
        "output": (result.stdout + result.stderr).strip(),
        "status": _status(),
    }


@app.post("/api/logout")
def api_logout() -> dict:
    for path in (STATE_PATH, COOKIES_PATH):
        path.unlink(missing_ok=True)
    return {"ok": True, "status": _status()}


# --------------------------------------------------------------------------- #
# background mail poller (opsional, MAIL_POLL_MINUTES > 0)
# --------------------------------------------------------------------------- #
def _start_mail_poller() -> None:
    def loop() -> None:
        while True:
            try:
                from scraper.mail_reader import config, fetch

                minutes = config()["poll_minutes"]
            except Exception:
                minutes = 0

            if minutes <= 0:
                time.sleep(60)
                continue

            time.sleep(minutes * 60)
            try:
                result = fetch()
                if result["events"]:
                    _event_store().add(result["events"])
            except Exception:
                pass  # poller tidak boleh bikin server mati

    threading.Thread(target=loop, daemon=True, name="mail-poller").start()


_start_mail_poller()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
