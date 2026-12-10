# event_check_bnmlg

Scraper data room booking / jadwal ruangan BINUS Maya (kampus Malang).

## Cara jalanin (paling cepat)

1. **Klik 2x `start.bat`** — otomatis install dependency (pertama kali) lalu
   menyalakan server.
2. Buka **http://127.0.0.1:8000/login** di browser.
3. Klik **Masuk dengan Microsoft**, ketik email + password di jendela
   Chromium yang muncul, selesaikan MFA. (Cuma perlu sekali.)
4. Setelah masuk, pilih:
   - **Dashboard** `/` → cek status session, tombol refresh
   - **Peminjaman Lab** `/rooms` → tabel booking, filter tanggal/lab
   - **Kalender** `/calendar` → import JSON / ambil dari email / tampilan kalender
5. Matikan server: tekan **CTRL+C** di jendela `start.bat`.

Kalau lebih nyaman lewat terminal:

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python web/app.py
```

Session sudah tersimpan di `.auth/state.json`, jadi biasanya nggak perlu login
lagi — klik **Cek & Refresh Session** di dashboard cukup.

## Status

- [x] Login BINUS Maya via Microsoft (OAuth2 authorization code flow)
- [x] Refresh session headless + session `requests` siap pakai
- [x] Scraper room booking / peminjaman lab (`getListRoom`, `getBookedRoom`, `getBookingShift`, `getDetailRoom`, + 4 status lainnya)
- [x] Kalender + parser JSON
- [x] Pembaca email IMAP (attachment/body JSON → kalender)
- [x] Export JSON distil (`start`, `end`, `data_from`, `status`, `event`, `comment`, `additional`)

## Cara login

Login-nya **nggak** scraping form. `acadservices` pakai Microsoft SSO, jadi yang
dilakukan script adalah menjalankan flow OAuth yang asli di browser yang kita
kendalikan, lalu memanen cookie session-nya.

```
LoginAD.php
  -> login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize
  -> LoginAD.php?code=...
  -> (server BINUS tukar code -> token -> set cookie PHPSESSID)
  -> dashboard
```

Parameter yang dipakai (terbaca dari `LoginAD.php`):

| Parameter     | Nilai                                              |
| ------------- | -------------------------------------------------- |
| tenant        | `3485b963-82ba-4a6f-810f-b5cc226ff898`             |
| client_id     | `6435970a-4248-4e70-95f4-e44325f6467e`             |
| scope         | `User.Read`                                        |
| response_type | `code`                                             |
| redirect_uri  | `https://acadservices.apps.binus.ac.id/LoginAD.php` |

Konsekuensinya: **session nggak bisa dibikin sendiri** dari luar. `code` cuma
bisa ditukar pakai client secret yang ada di server BINUS, dan `redirect_uri`-nya
sudah dikunci ke domain mereka. Jadi pendekatannya: jalankan flow asli di
browser otomatis, ambil cookie-nya.

### Instalasi

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

### Login pertama

```powershell
python auth/login.py
```

Jendela Chromium kebuka. Ketik email + password di situ, selesaikan MFA.
Setelah sampai dashboard, browser otomatis diarahkan ke
`https://acadservices.apps.binus.ac.id/newstaff/#/index`, lalu cookie disimpan
ke `.auth/state.json`. Tujuan ini bisa diganti lewat `BINUS_LANDING_URL` di `.env`.

Kalau mau email/password di-prefill otomatis, isi `.env` (lihat `.env.example`).
Kosongkan saja kalau lebih nyaman ngetik manual.

### Refresh session (tanpa login manual)

```powershell
python auth/session.py
python auth/session.py --cookies   # sekalian dump cookie buat requests
```

Exit code `0` = session hidup, `2` = perlu login manual lagi.

Cara kerjanya: buka `LoginAD.php` pakai state tersimpan, Microsoft lihat session
MS-nya masih hidup, balik ke `acadservices`, cookie baru tersimpan. Jadi yang
perlu login manual cuma kalau tenant minta re-auth (sign-in frequency / MFA).

## Scraper peminjaman lab / room booking

Halaman aslinya: `https://acadservices.apps.binus.ac.id/newstaff/#/room/roomBookingTransaction`

Semua endpoint ditemukan dari network page itu (prefix
`/services/ci/index.php/`):

| Endpoint | Payload | Isi |
| --- | --- | --- |
| `general/getFilterData` | `{listField:["DistinctPrevilegeLocation"]}` | daftar lokasi |
| `room/room/getBookingShift` | `{Location}` | 6 shift jam |
| `room/room/getListRoom` | `{Location}` | daftar ruangan |
| `room/room/getDetailRoom` | `{Location, Date}` | semua jadwal ruangan |
| `room/room/getBookedRoom` | `{Date, Location}` | peminjaman **requested** |
| `room/room/getApprovedRoom` | `{Date, Location}` | peminjaman **approved** |
| `room/room/getBlackoutRoom` | `{Location, Tgl}` | blackout |
| `room/room/getExamRoom` | `{Location, Date}` | ujian |
| `room/room/getCancelRejectedRoom` | `{Location, Date}` | cancel/rejected |

Pakai:

```powershell
python scraper/room_booking.py --date 2026-10-19
python scraper/room_booking.py --date 2026-10-19 --location MALANG --out output --print
```

Output: satu JSON per endpoint + `peminjaman_<tanggal>.json` (gabungan
booked + approved yang sudah dinormalisasi dan di-deduplikasi) +
`peminjaman_lab_<tanggal>.json` (khusus lab).

Filter lab memakai `FACILITY_TYPE` dari `getListRoom`: `Lab Mac`, `Lab PR`,
`Lab Gambar DKV`, `Computer Lab`, `Multimedia Room`, `Photography Room`,
`Pre Press Room`, `Drawing Room`, `Bengkel Furniture` (plus keyword "lab").
Tambah tipe baru di `LAB_FACILITY_TYPES` bila perlu.

```powershell
python scraper/room_booking.py --date 2026-10-19 --lab-only --print
# 69 ruangan (11 lab), 238 jadwal, 6 peminjaman (1 lab)
```

Atau dari Python:

```python
from scraper.room_booking import scrape
data = scrape("2026-10-19", location="MALANG")
print(data["peminjaman"])
```

## Kalender + parser JSON

Alur yang diminta mentor: `JSON diekspor → email → diterima → parse → kalender`.
Semua tahap sudah tersedia.

Buka `http://127.0.0.1:8000/calendar`.

- **Sinkron dari output** — baca semua `output/peminjaman*.json` ke kalender.
- **Sinkron langsung dari BINUS** — rentang tanggal maks 7 hari.
- **Import JSON** — tempel JSON dari email / pilih file `.json`. Parser menerima
  array, objek `{data:[...]}`, `{peminjaman:[...]}`, atau map `{"2026-10-19":[...]}`.
- **Hapus semua** — kosongkan store.

Event disimpan di `data/events.json` (di-gitignore) dengan bentuk:

```json
{
  "id": "hash stabil",
  "date": "YYYY-MM-DD", "start": "13:20", "end": "15:00",
  "title": "TUTORING", "room": "MLG0113A",
  "person": "NAMA", "status": "Requested",
  "source": "binus | import | output", "raw": {}
}
```

Dari Python:

```python
from scraper.events import parse_payload, EventStore
events = parse_payload(json_text)          # dari email
added, total = EventStore().add(events)
```

## Format JSON distil (output standar)

Semua event bisa diekspor ke format ringkas ini:

```json
{
  "start": "2026-10-19T07:20:00",
  "end": "2026-10-19T17:00:00",
  "data_from": "binusmaya",
  "status": "Requested",
  "event": "IP Coaching by Hellomotion DKV",
  "comment": "Ruang MLG0102 · TIFFANY NETHANIA SUSENO",
  "additional": {
    "Facility_ID": "MLG0102",
    "BinusianID": "BN001794680",
    "Description": "IP Coaching by Hellomotion DKV",
    "Telephone": "085646647107",
    "id": "51fdf1b66ce1b7bd",
    "room": "MLG0102",
    "person": "TIFFANY NETHANIA SUSENO",
    "source": "output"
  }
}
```

- `data_from`: `binusmaya` (scrape/output), `email`, atau `manual`.
  Bisa diganti lewat argumen/query `data_from` — tinggal ubah di
  `DATA_FROM_MAP` (`scraper/events.py`) kalau mau nama lain.
- `comment`: `Notes` dari data asli; kalau kosong, dibuat dari ruang + nama.
- `additional`: JSON asli lengkap (json di dalam json), termasuk `id`, `room`,
  `person`, `source`.

Cara export:

```powershell
python scraper/events.py --data-from binusmaya      # -> data/distilled.json
python scraper/room_booking.py --date 2026-10-19    # -> output/distilled_2026-10-19.json
```

Atau di UI `/calendar` klik **Download JSON**. Endpoint:
`GET /api/calendar/export?data_from=binusmaya`.

Format ini juga bisa di-import balik lewat **Import JSON** (ID stabil, nggak
bikin duplikat).

## Email → JSON → Kalender

`scraper/mail_reader.py` membaca email lewat IMAP, lalu mengambil JSON dari:
- attachment `.json` / `application/json`
- body email yang isinya langsung `[...]` atau `{...}` (fallback)

Event hasil parse langsung masuk `data/events.json`.

Konfigurasi di `.env` (lihat `.env.example`):

```ini
MAIL_IMAP_HOST=imap.gmail.com
MAIL_IMAP_PORT=993
MAIL_USER=nama@gmail.com
MAIL_PASSWORD=app-password       # jangan pakai password utama
MAIL_MAILBOX=INBOX
MAIL_MARK_SEEN=true
MAIL_FETCH_LIMIT=20
MAIL_POLL_MINUTES=0              # 0 = manual, misal 15 = tiap 15 menit
```

Untuk Microsoft 365, IMAP sering dinonaktifkan — pakai
`MAIL_OAUTH_TOKEN` (OAuth2 XOAUTH2) kalau tenant mengizinkan.

Pakai:
- UI: `/calendar` → tombol **Ambil dari Email**
- Endpoint: `POST /api/calendar/mail/fetch`, `GET /api/calendar/mail/config`
- Python:

```python
from scraper.mail_reader import fetch
from scraper.events import EventStore

result = fetch()                  # baca email, parse JSON
added, total = EventStore().add(result["events"])
```

Set `MAIL_POLL_MINUTES=15` kalau mau otomatis jalan di background tanpa klik.

## Web UI

Ada halaman login + dashboard lokal:

```powershell
python web/app.py
# buka http://127.0.0.1:8000/login
```

- `/login` — form email (opsional) + tombol **Masuk dengan Microsoft**.
  Tombol ini menjalankan `auth/login.py`, dan lognya ditampilkan live.
- `/` — status session: jumlah cookie, masa berlaku, tombol refresh & logout.
- `/rooms` — tabel peminjaman lab. Pilih tanggal + lokasi + checkbox "Hanya lab",
  lalu **Muat Data**. Data di-cache 5 menit per tanggal+lokasi supaya nggak
  hammer server kampus.
- `/calendar` — kalender + import JSON (lihat bagian Kalender).

**UI ini sengaja nggak punya kolom password.** Password tetap diketik di
domain resmi Microsoft. Kalau UI kita yang menerima password, itu pola
credential harvesting dan MFA tetap nggak bisa dilewati.

Session juga **terikat ke browser Playwright**, bukan ke Chrome/Edge harian.
Maka tombol **Buka Dashboard BIMAY** menjalankan browser ber-session itu,
bukan membuka link di browser biasa (yang nggak punya cookie dan bakal minta
login lagi).

Struktur web:

```
web/app.py               FastAPI + endpoint
web/pages/login.html     halaman login
web/pages/dashboard.html halaman status
web/pages/rooms.html     tabel peminjaman lab
web/pages/calendar.html  kalender + import JSON
web/static/style.css     styling
web/static/app.js        logic frontend (polling log live + tabel)
```

## Struktur

```
auth/login.py      # login interaktif sekali, simpan .auth/state.json
auth/session.py    # refresh headless + dump cookie
api/client.py      # requests.Session yang sudah terautentikasi
scraper/events.py  # parser JSON + store event kalender
scraper/mail_reader.py  # IMAP -> attachment/body JSON -> event
```

## Cek cepat

```powershell
python api/client.py
# status=200 len=23754 login_page=False
# final=https://acadservices.apps.binus.ac.id/newstaff/
```

Kalau `login_page=True`, artinya cookie sudah mati -> jalankan
`python auth/session.py` (atau `python auth/login.py` kalau sampai minta MFA).

## Catatan

- `.env` dan `.auth/` sudah di-gitignore. `state.json` setara token akses —
  jangan di-commit, jangan dishare.
- Dump API di root repo ini berisi data pribadi (nama, nomor HP, BinusianID).
  Jangan di-commit ulang; kalau perlu, bersihkan dari history.
- Kasih delay antar request. Ini server kampus, jangan di-hammer.
