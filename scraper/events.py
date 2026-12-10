"""
scraper/events.py

Parser + penyimpan event kalender.

Sumber event bisa dari:
  - hasil scrape BINUS (peminjaman / detail ruangan)
  - JSON yang dikirim lewat email (di-paste / di-upload ke UI)
  - file JSON di folder output/

Semua dinormalisasi ke bentuk event kalender:

    {
      "id": "<hash stabil>",
      "date": "YYYY-MM-DD",
      "start": "HH:MM",
      "end": "HH:MM",
      "title": "TUTORING DP",
      "room": "MLG0113A",
      "person": "NAMA",
      "status": "Requested",
      "source": "binus" | "import" | "output",
      "raw": { ... data asli ... }
    }

Store-nya: data/events.json (sudah di-gitignore).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STORE_PATH = ROOT / "data" / "events.json"

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _time(value: Any) -> str:
    """Ambil HH:MM dari '13:20:00.0000000' maupun '13:20'."""
    text = _text(value)
    match = re.search(r"(\d{1,2}:\d{2})", text)
    return match.group(1) if match else text[:5]


def _date(value: Any) -> str:
    text = _text(value)
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else ""


def event_id(event: dict) -> str:
    key = "|".join(
        [
            event.get("date", ""),
            event.get("start", ""),
            event.get("end", ""),
            event.get("room", ""),
            event.get("title", ""),
            event.get("person", ""),
        ]
    )
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def make_event(
    *,
    day: str,
    start: Any,
    end: Any,
    title: Any,
    room: Any = "",
    person: Any = "",
    status: Any = "",
    source: str = "import",
    raw: dict | None = None,
) -> dict | None:
    if not DATE_PATTERN.match(_text(day)):
        return None

    event = {
        "date": _text(day),
        "start": _time(start),
        "end": _time(end),
        "title": _text(title) or "(tanpa judul)",
        "room": _text(room),
        "person": _text(person),
        "status": _text(status),
        "source": source,
        "raw": raw or {},
    }
    event["id"] = event_id(event)
    return event


def dedupe(events: list[dict]) -> list[dict]:
    seen: set[str] = set()
    result = []
    for event in events:
        if event["id"] not in seen:
            seen.add(event["id"])
            result.append(event)
    return result


# --------------------------------------------------------------------------- #
# normalizers
# --------------------------------------------------------------------------- #
def from_peminjaman(records: list[dict], day: str, source: str = "binus") -> list[dict]:
    events = []
    for record in records:
        event = make_event(
            day=_text(record.get("Date")) or day,
            start=record.get("StartTime") or record.get("Meeting_Time_Start"),
            end=record.get("EndTime") or record.get("Meeting_Time_End"),
            title=record.get("Description") or record.get("Notes"),
            room=record.get("Facility_ID") or record.get("Room"),
            person=record.get("Name") or record.get("NAME"),
            status=record.get("Status") or record.get("CAMPUS_MTG_TYPE_DESCR"),
            source=source,
            raw=record,
        )
        if event:
            events.append(event)
    return events


def from_detail(records: list[dict], source: str = "binus") -> list[dict]:
    events = []
    for record in records:
        event = make_event(
            day=_date(record.get("MEETING_DT")),
            start=record.get("MEETING_TIME_START"),
            end=record.get("MEETING_TIME_END"),
            title=(
                record.get("Description")
                or record.get("COURSE_TITLE_LONG")
                or record.get("CAMPUS_MTG_TYPE_DESCR")
            ),
            room=record.get("FACILITY_ID") or record.get("ROOM"),
            person=record.get("NAME"),
            status=record.get("CAMPUS_MTG_TYPE_DESCR"),
            source=source,
            raw=record,
        )
        if event:
            events.append(event)
    return events


def normalize_any(record: dict, source: str = "import", day: str | None = None) -> dict | None:
    """Normalisasi satu record dengan field nama apa pun (hasil parse email)."""
    # Format distil bisa di-import balik: data_from -> source
    origin = str(record.get("data_from") or "").strip().lower()
    if origin in ("binusmaya", "binus"):
        source = "binus"
    elif origin in ("email", "manual"):
        source = origin

    # Format distil: field asli ada di dalam "additional", gabungkan supaya
    # room/person/Facility_ID tetap terbaca saat JSON di-import ulang.
    additional = record.get("additional")
    raw_for_event = additional if isinstance(additional, dict) else record
    if isinstance(additional, dict):
        record = {
            **additional,
            **{key: value for key, value in record.items() if key != "additional"},
        }

    record_day = (
        _date(record.get("start"))
        or _date(record.get("date"))
        or _date(record.get("Date"))
        or _date(record.get("MEETING_DT"))
        or _date(record.get("meeting_date"))
        or _text(day)
    )
    return make_event(
        day=record_day,
        start=(
            record.get("start")
            or record.get("Start")
            or record.get("StartTime")
            or record.get("Meeting_Time_Start")
            or record.get("MEETING_TIME_START")
            or record.get("time_start")
        ),
        end=(
            record.get("end")
            or record.get("End")
            or record.get("EndTime")
            or record.get("Meeting_Time_End")
            or record.get("MEETING_TIME_END")
            or record.get("time_end")
        ),
        title=(
            record.get("title")
            or record.get("Title")
            or record.get("event")
            or record.get("Event")
            or record.get("Description")
            or record.get("description")
            or record.get("COURSE_TITLE_LONG")
            or record.get("subject")
            or record.get("CAMPUS_MTG_TYPE_DESCR")
        ),
        room=(
            record.get("room")
            or record.get("Room")
            or record.get("Facility_ID")
            or record.get("FACILITY_ID")
            or record.get("ROOM")
        ),
        person=(
            record.get("person")
            or record.get("Name")
            or record.get("NAME")
            or record.get("nama")
            or record.get("BinusianID")
        ),
        status=record.get("status") or record.get("Status"),
        source=source,
        raw=raw_for_event,
    )


def parse_structure(data: Any, source: str = "import", day: str | None = None) -> list[dict]:
    """Telusuri struktur JSON apa pun dan tarik semua record yang mirip event."""
    events: list[dict] = []

    if isinstance(data, list):
        for item in data:
            events.extend(parse_structure(item, source, day))
        return events

    if isinstance(data, dict):
        # kunci tanggal -> list event
        for key, value in data.items():
            if DATE_PATTERN.match(_text(key)) and isinstance(value, list):
                events.extend(parse_structure(value, source, key))

        # container umum
        for key in ("peminjaman", "lab_peminjaman", "data", "events", "booked", "approved", "records", "items"):
            value = data.get(key)
            if isinstance(value, list):
                events.extend(
                    parse_structure(value, source, _date(data.get("date")) or day)
                )

        # satu record
        looks_like_record = any(
            key in data
            for key in (
                "Facility_ID",
                "FACILITY_ID",
                "MEETING_DT",
                "start",
                "StartTime",
                "StartTime",
                "time_start",
                "title",
            )
        )
        if looks_like_record:
            event = normalize_any(data, source, day)
            if event:
                events.append(event)

    return dedupe(events)


def parse_payload(text: str, source: str = "import") -> list[dict]:
    """Parse JSON mentah (dari email / textarea) jadi event kalender."""
    data = json.loads(text)
    return parse_structure(data, source)


# --------------------------------------------------------------------------- #
# store
# --------------------------------------------------------------------------- #
class EventStore:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def save(self, events: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        ordered = sorted(events, key=lambda e: (e.get("date", ""), e.get("start", "")))
        self.path.write_text(
            json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def add(self, events: list[dict]) -> tuple[int, int]:
        """Return (jumlah event baru, total event setelah disimpan)."""
        current = {event["id"]: event for event in self.load()}
        before = len(current)
        for event in dedupe(events):
            current.setdefault(event["id"], event)
        all_events = list(current.values())
        self.save(all_events)
        return len(all_events) - before, len(all_events)

    def all(self) -> list[dict]:
        return self.load()

    def clear(self) -> int:
        count = len(self.load())
        self.save([])
        return count

    def by_month(self, month: str) -> list[dict]:
        """month = YYYY-MM"""
        return [e for e in self.load() if str(e.get("date", "")).startswith(month)]


# --------------------------------------------------------------------------- #
# format distil (output standar)
# --------------------------------------------------------------------------- #
DATA_FROM_MAP = {
    "binus": "binusmaya",
    "output": "binusmaya",
    "binusmaya": "binusmaya",
    "email": "email",
    "import": "manual",
    "manual": "manual",
}


def _iso_datetime(day: Any, clock: Any) -> str:
    day_text = _date(day) or _text(day)
    clock_text = _time(clock) or "00:00"
    return f"{day_text}T{clock_text}:00" if day_text else ""


def _comment_of(event: dict) -> str:
    raw = event.get("raw") or {}
    for key in ("comment", "Comment", "Notes", "notes", "Catatan"):
        if raw.get(key):
            return _text(raw[key])

    description = _text(raw.get("Description") or raw.get("description"))
    if description and description != _text(event.get("title")):
        return description

    parts = []
    if event.get("room"):
        parts.append(f"Ruang {event['room']}")
    if event.get("person"):
        parts.append(_text(event["person"]))
    return " · ".join(parts)


def distill(event: dict, data_from: str | None = None) -> dict:
    """
    Ubah event internal jadi format distil:

        {
          "start": "2026-10-19T13:20:00",
          "end": "2026-10-19T15:00:00",
          "data_from": "binusmaya",
          "status": "Requested",
          "event": "Class tutoring",
          "comment": "...",
          "additional": { ...json asli... }
        }

    `data_from` bisa diganti lewat argumen (misal "binusmaya", "email", "manual").
    """
    raw = event.get("raw") or {}
    source = _text(event.get("source")).lower()
    origin = data_from or DATA_FROM_MAP.get(source, source or "binusmaya")

    additional = dict(raw)
    additional.update(
        {
            "id": event.get("id"),
            "room": event.get("room"),
            "person": event.get("person"),
            "source": source,
        }
    )

    return {
        "start": _iso_datetime(event.get("date"), event.get("start")),
        "end": _iso_datetime(event.get("date"), event.get("end")),
        "data_from": origin,
        "status": _text(event.get("status")),
        "event": _text(event.get("title")),
        "comment": _comment_of(event),
        "additional": additional,
    }


def distill_all(events: list[dict], data_from: str | None = None) -> list[dict]:
    result = [distill(event, data_from) for event in events]
    return sorted(result, key=lambda item: (item["start"], item["end"]))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Export event kalender ke format distil")
    parser.add_argument("--out", default=str(ROOT / "data" / "distilled.json"))
    parser.add_argument(
        "--data-from",
        default=None,
        help='Nilai field data_from, misal "binusmaya" (default: dari sumber event)',
    )
    arguments = parser.parse_args()

    exported = distill_all(EventStore().all(), arguments.data_from)
    output_path = Path(arguments.out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"{len(exported)} event -> {output_path}")
    print(json.dumps(exported[:2], ensure_ascii=False, indent=2))
