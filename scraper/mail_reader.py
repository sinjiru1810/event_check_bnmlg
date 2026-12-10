"""
scraper/mail_reader.py

Pembaca email IMAP untuk alur automation mentor:
    email diterima -> attachment/body JSON -> parse -> event kalender

Mendukung:
  - login password biasa (app password disarankan)
  - OAuth2 XOAUTH2 (MAIL_OAUTH_TOKEN)

Semua konfigurasi dibaca dari environment / .env. Tidak ada password yang
ditulis ke kode atau file lain.

Env:
    MAIL_IMAP_HOST      wajib, cth imap.gmail.com / outlook.office365.com
    MAIL_IMAP_PORT      default 993
    MAIL_USER           wajib
    MAIL_PASSWORD       dipakai kalau MAIL_OAUTH_TOKEN kosong
    MAIL_OAUTH_TOKEN    opsional, access token OAuth2
    MAIL_MAILBOX        default INBOX
    MAIL_MARK_SEEN      default true (tandai email sudah dibaca setelah diambil)
    MAIL_FETCH_LIMIT    default 20
    MAIL_POLL_MINUTES   default 0 = mati; > 0 = ambil otomatis tiap N menit
"""

from __future__ import annotations

import email
import imaplib
import json
import os
import re
import sys
from email.header import decode_header, make_header
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scraper.events import dedupe, parse_payload  # noqa: E402

ENV_PATH = ROOT / ".env"


class MailError(RuntimeError):
    """Konfigurasi/otentikasi email bermasalah."""


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #
def _load_env(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def config() -> dict[str, Any]:
    _load_env()
    return {
        "host": os.environ.get("MAIL_IMAP_HOST", "").strip(),
        "port": int(os.environ.get("MAIL_IMAP_PORT", "993") or 993),
        "user": os.environ.get("MAIL_USER", "").strip(),
        "password": os.environ.get("MAIL_PASSWORD", ""),
        "oauth_token": os.environ.get("MAIL_OAUTH_TOKEN", "").strip(),
        "mailbox": os.environ.get("MAIL_MAILBOX", "INBOX").strip() or "INBOX",
        "mark_seen": os.environ.get("MAIL_MARK_SEEN", "true").strip().lower()
        in ("1", "true", "yes", "on"),
        "limit": int(os.environ.get("MAIL_FETCH_LIMIT", "20") or 20),
        "poll_minutes": int(os.environ.get("MAIL_POLL_MINUTES", "0") or 0),
    }


def configured() -> bool:
    cfg = config()
    return bool(cfg["host"] and cfg["user"] and (cfg["password"] or cfg["oauth_token"]))


def public_config() -> dict[str, Any]:
    """Config aman ditampilkan di UI (tanpa password/token)."""
    cfg = config()
    return {
        "configured": configured(),
        "host": cfg["host"],
        "user": cfg["user"],
        "mailbox": cfg["mailbox"],
        "mark_seen": cfg["mark_seen"],
        "limit": cfg["limit"],
        "poll_minutes": cfg["poll_minutes"],
        "auth": "oauth2" if cfg["oauth_token"] else ("password" if cfg["password"] else "-"),
    }


# --------------------------------------------------------------------------- #
# parsing email
# --------------------------------------------------------------------------- #
def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _parts(message: email.message.Message):
    if message.is_multipart():
        yield from message.walk()
    else:
        yield message


def extract_json(message: email.message.Message) -> list[tuple[str, str]]:
    """Ambil JSON dari attachment .json / application/json, atau dari body."""
    found: list[tuple[str, str]] = []

    for part in _parts(message):
        if part.get_content_maintype() == "multipart":
            continue
        filename = _decode_header(part.get_filename() or "")
        content_type = part.get_content_type()
        if filename.lower().endswith(".json") or content_type == "application/json":
            payload = part.get_payload(decode=True)
            if payload:
                found.append(
                    (
                        filename or "attachment.json",
                        payload.decode("utf-8-sig", errors="replace"),
                    )
                )

    if not found:
        for part in _parts(message):
            if part.get_content_type() != "text/plain":
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            text = payload.decode("utf-8-sig", errors="replace").strip()
            if text.startswith("[") or text.startswith("{"):
                found.append(("body", text))
                break

    return found


# --------------------------------------------------------------------------- #
# IMAP fetch
# --------------------------------------------------------------------------- #
def _connect(cfg: dict[str, Any]) -> imaplib.IMAP4_SSL:
    try:
        imap = imaplib.IMAP4_SSL(cfg["host"], cfg["port"])
    except Exception as exc:
        raise MailError(f"Gagal konek ke {cfg['host']}:{cfg['port']}: {exc}") from exc

    try:
        if cfg["oauth_token"]:
            auth = f"user={cfg['user']}\x01auth=Bearer {cfg['oauth_token']}\x01\x01"
            imap.authenticate("XOAUTH2", lambda _: auth.encode())
        else:
            imap.login(cfg["user"], cfg["password"])
    except Exception as exc:
        try:
            imap.logout()
        except Exception:
            pass
        raise MailError(f"Login email gagal: {exc}") from exc

    return imap


def fetch(
    limit: int | None = None,
    mark_seen: bool | None = None,
    mailbox: str | None = None,
) -> dict[str, Any]:
    """Ambil email, ekstrak JSON, parse jadi event. Tidak menyimpan ke store."""
    cfg = config()
    if not configured():
        raise MailError(
            "Email belum dikonfigurasi. Isi MAIL_IMAP_HOST, MAIL_USER, dan "
            "MAIL_PASSWORD (atau MAIL_OAUTH_TOKEN) di file .env."
        )

    use_limit = limit if limit is not None else cfg["limit"]
    mark = mark_seen if mark_seen is not None else cfg["mark_seen"]
    target_mailbox = mailbox or cfg["mailbox"]

    imap = _connect(cfg)
    messages: list[dict[str, Any]] = []
    all_events: list[dict] = []

    try:
        status, _ = imap.select(target_mailbox)
        if status != "OK":
            raise MailError(f"Mailbox '{target_mailbox}' tidak bisa dibuka.")

        criteria = "UNSEEN" if mark else "ALL"
        status, data = imap.search(None, criteria)
        if status != "OK":
            raise MailError("Gagal mencari email di mailbox.")

        uids = data[0].split() if data and data[0] else []
        uids = list(reversed(uids))[:use_limit]

        for uid in uids:
            status, message_data = imap.fetch(uid, "(RFC822)")
            if status != "OK" or not message_data or not message_data[0]:
                continue

            message = email.message_from_bytes(message_data[0][1])
            payloads = extract_json(message)
            events: list[dict] = []
            errors: list[str] = []

            for name, text in payloads:
                try:
                    events.extend(parse_payload(text, source="email"))
                except json.JSONDecodeError as exc:
                    errors.append(f"{name}: JSON tidak valid ({exc.msg})")
                except Exception as exc:
                    errors.append(f"{name}: {exc}")

            messages.append(
                {
                    "uid": uid.decode(errors="replace"),
                    "subject": _decode_header(message.get("Subject")),
                    "from": _decode_header(message.get("From")),
                    "date": _decode_header(message.get("Date")),
                    "attachments": [name for name, _ in payloads],
                    "events": len(events),
                    "errors": errors,
                }
            )
            all_events.extend(events)

            if mark and events:
                imap.store(uid, "+FLAGS", "\\Seen")

        try:
            imap.close()
        except Exception:
            pass
    finally:
        try:
            imap.logout()
        except Exception:
            pass

    clean_events = dedupe(all_events)
    return {
        "mailbox": target_mailbox,
        "scanned": len(uids),
        "messages": messages,
        "events": clean_events,
        "parsed": len(clean_events),
    }
