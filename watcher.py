#!/usr/bin/env python3
"""Tennisplatz-Wächter: sucht freie Plätze bei Eversports und eBusy und meldet neue Treffer per E-Mail.

Aufruf:
    python3 watcher.py --dry-run          # nur anzeigen, nichts senden, nichts speichern
    python3 watcher.py                    # neue Treffer per E-Mail melden (SMTP_* Variablen nötig)

E-Mail-Einstellungen über Umgebungsvariablen:
    SMTP_HOST, SMTP_PORT (Standard 587), SMTP_USER, SMTP_PASS, MAIL_FROM (Standard SMTP_USER), MAIL_TO
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HERE = Path(__file__).resolve().parent
UA = "Mozilla/5.0 (compatible; tennis-watcher/0.1; private use, polls every 15 min)"
WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


@dataclass(frozen=True)
class Unit:
    """Ein freies Zeitstück (z. B. 30 oder 60 Minuten) auf einem Platz."""
    venue: str
    court: str
    day: date
    start: int  # Minuten ab Mitternacht
    end: int
    price: str | None
    link: str


# ---------------------------------------------------------------- HTTP

def http(url: str, *, data: dict | None = None, headers: dict | None = None) -> str:
    h = {"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9"}
    h.update(headers or {})
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    req = urllib.request.Request(url, data=body, headers=h)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def hm(s: str) -> int:
    """'2130', '21:30' oder '00:00' (als Tagesende) -> Minuten."""
    s = s.replace(":", "")
    m = int(s[:-2]) * 60 + int(s[-2:])
    return m


# ---------------------------------------------------------------- Eversports

class _FreeCells(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells: list[dict] = []

    def handle_starttag(self, tag, attrs):
        if tag != "td":
            return
        a = dict(attrs)
        if a.get("data-state") == "free" and a.get("data-start") and a.get("data-court"):
            self.cells.append(a)


def eversports_units(v: dict, start: date, end: date) -> list[Unit]:
    base = "https://www.eversports.de"
    s = v["sport"]
    link = f"{base}/sb/{v['facility_slug']}"
    out: list[Unit] = []
    d = start
    while d <= end:
        # 1) Raster der buchbaren Zeiten (inkl. Preis) für 7 Tage
        html = http(f"{base}/api/booking/calendar/update", data={
            "facilityId": v["facility_id"], "facilitySlug": v["facility_slug"],
            "sport[id]": s["id"], "sport[slug]": s["slug"], "sport[name]": s["name"], "sport[uuid]": s["uuid"],
            "date": d.isoformat(), "type": "user",
        }, headers={"X-Requested-With": "XMLHttpRequest"})
        p = _FreeCells()
        p.feed(html)
        if not p.cells:  # jenseits des Buchungsfensters der Anlage
            break
        # 2) Belegte Zeiten für dieselben 7 Tage (Startzeiten im 30-Minuten-Takt)
        q = [("facilityId", v["facility_id"]), ("startDate", d.isoformat())] + [("courts[]", c) for c in v["courts"]]
        booked_json = json.loads(http(f"{base}/api/slot?{urllib.parse.urlencode(q)}",
                                      headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}))
        slots = booked_json.get("slots") if isinstance(booked_json, dict) else None
        if isinstance(slots, dict):  # außerhalb des Buchungsfensters: {"slots": {"slots": []}}
            slots = slots.get("slots")
        if not isinstance(slots, list):
            raise ValueError(f"unerwartete Antwort von /api/slot: {str(booked_json)[:120]}")
        booked: dict[tuple[str, str], list[int]] = {}
        for b in slots:
            booked.setdefault((str(b["court"]), b["date"]), []).append(hm(b["start"]))
        for c in p.cells:
            court = c["data-court"]
            if court not in v["courts"]:
                continue
            st, en = hm(c["data-start"]), hm(c["data-end"])
            if en <= st:
                en += 24 * 60
            if any(st <= b < en for b in booked.get((court, c["data-date"]), [])):
                continue
            out.append(Unit(v["name"], v["courts"][court], date.fromisoformat(c["data-date"]), st, en,
                            c.get("data-price"), link))
        d += timedelta(days=7)
        time.sleep(1)
    return out


# ---------------------------------------------------------------- eBusy

def ebusy_units(v: dict, days: list[date]) -> list[Unit]:
    out: list[Unit] = []
    begin, finish, step = hm(v["day_begin"]), hm(v["day_end"]), int(v["clock_minutes"])
    seen_days: set[str] = set()
    for d in days:
        us = d.strftime("%m/%d/%Y")
        if us in seen_days:
            continue
        url = f"https://{v['host']}/court-module/{v['module_id']}?currentDate={urllib.parse.quote(us, safe='')}&timestamp="
        data = json.loads(http(url, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}))
        res = data.get("reservations", [])
        # Antwort deckt 2 Tage ab
        covered = {r["date"] for r in res} | {us}
        seen_days |= covered
        busy: dict[tuple[str, str], list[tuple[int, int]]] = {}
        for r in res:
            f, t = hm(r["fromTime"]), hm(r["toTime"])
            if t <= f:
                t = 24 * 60
            busy.setdefault((str(r["court"]), r["date"]), []).append((f, t))
        for dd in sorted(covered):
            day = datetime.strptime(dd, "%m/%d/%Y").date()
            link = f"https://{v['host']}/court-module/{v['module_id']}?currentDate={urllib.parse.quote(dd, safe='')}"
            for court, cname in v["courts"].items():
                spans = busy.get((court, dd), [])
                for st in range(begin, finish, step):
                    en = st + step
                    if any(f < en and t > st for f, t in spans):
                        continue
                    out.append(Unit(v["name"], cname, day, st, en, None, link))
        time.sleep(1)
    return out


# ---------------------------------------------------------------- Abgleich

def in_windows(u: Unit, windows: list[dict]) -> bool:
    wd = WEEKDAYS[u.day.weekday()]
    return any(w["weekday"] == wd and hm(w["from"]) <= u.start and u.end <= hm(w["to"]) for w in windows)


def blocks(units: list[Unit], min_minutes: int) -> list[list[Unit]]:
    """Fasst aufeinanderfolgende freie Stücke je Platz zu Blöcken zusammen."""
    units = sorted(set(units), key=lambda u: (u.venue, u.day, u.court, u.start))
    out: list[list[Unit]] = []
    for u in units:
        if out and out[-1][-1].venue == u.venue and out[-1][-1].court == u.court \
                and out[-1][-1].day == u.day and out[-1][-1].end == u.start:
            out[-1].append(u)
        else:
            out.append([u])
    return [b for b in out if b[-1].end - b[0].start >= min_minutes]


def fmt_t(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def key(u: Unit) -> str:
    return f"{u.venue}|{u.court}|{u.day.isoformat()}|{u.start}"


def render(bl: list[list[Unit]]) -> str:
    lines: list[str] = []
    last = None
    for b in sorted(bl, key=lambda b: (b[0].day, b[0].start, b[0].venue, b[0].court)):
        u0, u1 = b[0], b[-1]
        head = f"{WEEKDAYS[u0.day.weekday()]} {u0.day.strftime('%d.%m.%Y')}"
        if head != last:
            lines.append(f"\n{head}")
            last = head
        price = f", {u0.price} € pro Einheit" if u0.price else ""
        lines.append(f"  {fmt_t(u0.start)}–{fmt_t(u1.end)}  {u0.venue}, {u0.court}{price}\n      {u0.link}")
    return "\n".join(lines).strip()


def send_mail(subject: str, text: str) -> None:
    env = lambda k, d="": (os.environ.get(k) or d).strip()
    host = env("SMTP_HOST")
    port = int(env("SMTP_PORT", "587"))
    user = env("SMTP_USER")
    pw = env("SMTP_PASS").replace(" ", "")  # Google zeigt App-Passwörter mit Leerzeichen an
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = env("MAIL_FROM") or user
    msg["To"] = env("MAIL_TO")
    msg.set_content(text)
    with smtplib.SMTP(host, port, timeout=30) as s:
        s.starttls()
        s.login(user, pw)
        s.send_message(msg)


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--state", default=str(HERE / "state.json"))
    ap.add_argument("--dry-run", action="store_true", help="nur anzeigen, nichts senden oder speichern")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    now = datetime.now(TZ)
    today = now.date()
    last = today + timedelta(days=int(cfg.get("days_ahead", 28)))
    wanted = {w["weekday"] for w in cfg["windows"]}
    days = [today + timedelta(days=i) for i in range((last - today).days + 1)
            if WEEKDAYS[(today + timedelta(days=i)).weekday()] in wanted]

    units: list[Unit] = []
    errors: list[str] = []
    for v in cfg["venues"]:
        try:
            if v["portal"] == "eversports":
                units += eversports_units(v, today, last)
            elif v["portal"] == "ebusy":
                units += ebusy_units(v, days)
        except Exception as e:  # eine kaputte Quelle soll die anderen nicht stoppen
            errors.append(f"{v['name']}: {type(e).__name__}: {e}")

    now_min = now.hour * 60 + now.minute
    units = [u for u in units if today <= u.day <= last and in_windows(u, cfg["windows"])
             and not (u.day == today and u.start < now_min)]
    found = blocks(units, int(cfg.get("min_minutes", 60)))

    state_path = Path(args.state)
    seen: set[str] = set(json.loads(state_path.read_text())) if state_path.exists() else set()
    new = [b for b in found if any(key(u) not in seen for u in b)]

    if args.dry_run:
        print(f"{len(found)} passende freie Blöcke, davon {len(new)} neu seit der letzten Meldung.\n")
        print(render(found) or "Keine freien Plätze in deinen Zeitfenstern.")
    elif new:
        n = len(new)
        send_mail(f"Tennis: {n} {'neuer freier Platz' if n == 1 else 'neue freie Plätze'}", render(new))
    if errors:
        print("Fehler:\n  " + "\n  ".join(errors), file=sys.stderr)

    if not args.dry_run:
        current = {key(u) for b in found for u in b}
        state_path.write_text(json.dumps(sorted(current)))  # nur aktuelle Slots merken: wird ein Platz wieder frei, kommt erneut eine Meldung
    return 1 if errors and not found else 0


if __name__ == "__main__":
    sys.exit(main())
