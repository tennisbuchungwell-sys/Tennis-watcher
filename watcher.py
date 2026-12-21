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
#
# Jede Anlage hat eigene Regeln (config.json -> venues[].rules):
#   days       Wochentage, z. B. ["Do", "Fr"]
#   from, to   Zeitfenster, z. B. "11:00" bis "14:00"
#   mode       "show"       jede freie Stunde zeigen
#              "two_hours"  nur zeigen, wenn 2 Stunden am Stück spielbar sind (auch über zwei Plätze)
#              "two_courts" nur Stunden zeigen, in denen mind. 2 Plätze gleichzeitig frei sind
#   highlight  true: Zeiträume mit 2 Stunden am Stück rot hinterlegen


@dataclass
class Line:
    venue: str
    day: date
    start: int
    end: int
    detail: str          # z. B. "Platz 1 12:00–13:00, Platz 3 13:00–14:00"
    tag: str             # z. B. "2 Std. am Stück"
    red: bool
    keys: frozenset
    link: str
    price: str | None
    new: bool = False


def fmt_t(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def ukey(venue: str, court: str, day: date, start: int) -> str:
    return f"{venue}|{court}|{day.isoformat()}|{start}"


def merge(iv: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def court_intervals(units: list[Unit]) -> dict[str, list[tuple[int, int]]]:
    per: dict[str, list[tuple[int, int]]] = {}
    for u in units:
        per.setdefault(u.court, []).append((u.start, u.end))
    return {c: merge(iv) for c, iv in per.items()}


def evaluate(units: list[Unit], venue: dict, day: date, now_min: int | None) -> list[Line]:
    """Wendet die Regeln einer Anlage auf die freien Stücke eines Tages an."""
    if not units:
        return []
    wd = WEEKDAYS[day.weekday()]
    link, price = units[0].link, next((u.price for u in units if u.price), None)
    lines: list[Line] = []
    for r in venue.get("rules", []):
        if wd not in r["days"]:
            continue
        wf, wt = hm(r["from"]), hm(r["to"])
        if now_min is not None:
            wf = max(wf, -(-now_min // 30) * 30)  # heute nur noch kommende Zeiten
        if wt - wf < 60:
            continue
        mode = r.get("mode", "show")
        # freie Zeiträume je Platz, auf das Fenster zugeschnitten, mind. 60 Minuten
        clipped = {c: [(max(a, wf), min(b, wt)) for a, b in iv if min(b, wt) - max(a, wf) >= 60]
                   for c, iv in court_intervals(units).items()}
        clipped = {c: iv for c, iv in clipped.items() if iv}

        if mode == "two_courts":
            for st in range(wf, wt - 59, 60):
                free = [c for c, iv in clipped.items() if any(a <= st and st + 60 <= b for a, b in iv)]
                if len(free) >= 2:
                    keys = frozenset(ukey(venue["name"], c, day, st) for c in free)
                    lines.append(Line(venue["name"], day, st, st + 60, ", ".join(sorted(free)),
                                      f"{len(free)} Plätze gleichzeitig", bool(r.get("highlight")), keys, link, price))
            continue

        need = 120 if mode == "two_hours" else 60
        for a, b in merge([x for iv in clipped.values() for x in iv]):
            if b - a < need:
                continue
            parts, keys = [], set()
            for c in sorted(clipped):
                for ca, cb in clipped[c]:
                    if ca < b and cb > a:
                        parts.append((ca, c, cb))
                        keys |= {ukey(venue["name"], c, day, m) for m in range(ca, cb, 30)}
            byspan: dict[tuple[int, int], list[str]] = {}
            for ca, c, cb in parts:
                byspan.setdefault((ca, cb), []).append(c)
            detail = " · ".join(f"{fmt_t(ca)}–{fmt_t(cb)}: {', '.join(cs)}" for (ca, cb), cs in sorted(byspan.items()))
            two = b - a >= 120
            lines.append(Line(venue["name"], day, a, b, detail, "2 Std. am Stück" if two else "",
                              two and bool(r.get("highlight")), frozenset(keys), link, price))
    return lines


# ---------------------------------------------------------------- E-Mail

DAYNAMES = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


def group(lines: list[Line]) -> dict[date, dict[str, list[Line]]]:
    g: dict[date, dict[str, list[Line]]] = {}
    for ln in sorted(lines, key=lambda x: (x.day, x.venue, x.start)):
        g.setdefault(ln.day, {}).setdefault(ln.venue, []).append(ln)
    return g


def render_text(lines: list[Line]) -> str:
    out: list[str] = []
    for day, venues in group(lines).items():
        out.append(f"{DAYNAMES[day.weekday()]}, {day.strftime('%d.%m.%Y')}")
        for venue, lns in venues.items():
            out.append(f"  {venue}")
            for ln in lns:
                flags = " ".join(x for x in ["[NEU]" if ln.new else "", f"[{ln.tag}]" if ln.tag else ""] if x)
                out.append(f"    {fmt_t(ln.start)}–{fmt_t(ln.end)}  {flags}".rstrip())
                out.append(f"        {ln.detail}")
            out.append(f"    Buchen: {lns[0].link}")
        out.append("")
    return "\n".join(out).strip()


def render_html(lines: list[Line]) -> str:
    from html import escape as e
    td = "padding:6px 10px;border-bottom:1px solid #eee;vertical-align:top;"
    parts = ['<div style="font-family:-apple-system,Helvetica,Arial,sans-serif;font-size:14px;color:#222;max-width:640px">',
             '<p style="margin:0 0 12px">Freie Tennisplätze in deinen Zeitfenstern. '
             '<span style="background:#fde2e1;padding:1px 6px;border-radius:4px">Rot</span> = 2 Stunden am Stück spielbar. '
             '<b>NEU</b> = seit der letzten Mail frei geworden. Gebuchte Plätze tauchen nicht mehr auf.</p>']
    for day, venues in group(lines).items():
        parts.append(f'<h3 style="margin:20px 0 6px;font-size:16px;border-bottom:2px solid #222;padding-bottom:4px">'
                     f'{DAYNAMES[day.weekday()]}, {day.strftime("%d.%m.%Y")}</h3>')
        for venue, lns in venues.items():
            price = f' · {e(lns[0].price)} € je Einheit' if lns[0].price else ""
            parts.append(f'<div style="margin:10px 0 4px;font-weight:600">{e(venue)}'
                         f'<span style="font-weight:400;color:#666">{price} · '
                         f'<a href="{e(lns[0].link)}" style="color:#0b65c2">buchen</a></span></div>')
            parts.append('<table style="border-collapse:collapse;width:100%">')
            for ln in lns:
                bg = "background:#fde2e1;" if ln.red else ""
                badges = ""
                if ln.new:
                    badges += '<span style="background:#0b65c2;color:#fff;font-size:11px;padding:1px 5px;border-radius:3px;margin-left:6px">NEU</span>'
                if ln.tag:
                    badges += f'<span style="color:#b42318;font-size:12px;margin-left:6px">{e(ln.tag)}</span>'
                parts.append(f'<tr style="{bg}"><td style="{td}white-space:nowrap;font-weight:600;width:110px">'
                             f'{fmt_t(ln.start)}–{fmt_t(ln.end)}</td>'
                             f'<td style="{td}">{"<br>".join(e(x) for x in ln.detail.split(" · "))}{badges}</td></tr>')
            parts.append('</table>')
    parts.append('</div>')
    return "".join(parts)


def send_mail(subject: str, text: str, html: str) -> None:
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
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(host, port, timeout=30) as s:
        s.starttls()
        s.login(user, pw)
        s.send_message(msg)


# ---------------------------------------------------------------- Dashboard

def to_json(cfg: dict, now: datetime, lines: list[Line], windows: list[dict], errors: list[str]) -> dict:
    """Daten für dashboard/index.html: Treffer, Zeitfenster und Fehler dieses Laufs."""
    return {
        "generated": now.isoformat(timespec="seconds"),
        "days_ahead": int(cfg.get("days_ahead", 28)),
        "venues": [{"name": v["name"], "portal": v["portal"]} for v in cfg["venues"]],
        "windows": windows,
        "errors": errors,
        "slots": [{"venue": ln.venue, "date": ln.day.isoformat(), "from": fmt_t(ln.start), "to": fmt_t(ln.end),
                   "minutes": ln.end - ln.start, "detail": ln.detail, "tag": ln.tag, "red": ln.red,
                   "price": ln.price, "link": ln.link}
                  for ln in sorted(lines, key=lambda x: (x.day, x.start, x.venue))],
    }


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--state", default=str(HERE / "state.json"))
    ap.add_argument("--dry-run", action="store_true", help="nur anzeigen, nichts senden oder speichern")
    ap.add_argument("--html", help="HTML-Vorschau der Mail in diese Datei schreiben")
    ap.add_argument("--json", help="alle Treffer fürs Dashboard als JSON in diese Datei schreiben")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    now = datetime.now(TZ)
    today = now.date()
    last = today + timedelta(days=int(cfg.get("days_ahead", 28)))
    now_min = now.hour * 60 + now.minute

    lines: list[Line] = []
    errors: list[str] = []
    failed: set[str] = set()
    windows: list[dict] = []  # alle Zeitfenster je Tag, auch ohne Treffer (fürs Dashboard)
    for v in cfg["venues"]:
        wanted = {d for r in v.get("rules", []) for d in r["days"]}
        days = [today + timedelta(days=i) for i in range((last - today).days + 1)
                if WEEKDAYS[(today + timedelta(days=i)).weekday()] in wanted]
        if not days:
            continue
        for d in days:
            for r in v.get("rules", []):
                if WEEKDAYS[d.weekday()] in r["days"]:
                    windows.append({"venue": v["name"], "date": d.isoformat(), "from": r["from"], "to": r["to"],
                                    "mode": r.get("mode", "show")})
        try:
            if v["portal"] == "eversports":
                units = eversports_units(v, today, last)
            else:
                units = ebusy_units(v, days)
        except Exception as e:  # eine kaputte Quelle soll die anderen nicht stoppen
            errors.append(f"{v['name']}: {type(e).__name__}: {e}")
            failed.add(v["name"])
            continue
        per_day: dict[date, list[Unit]] = {}
        for u in units:
            per_day.setdefault(u.day, []).append(u)
        for d in days:
            lines += evaluate(per_day.get(d, []), v, d, now_min if d == today else None)

    state_path = Path(args.state)
    seen: set[str] = set(json.loads(state_path.read_text())) if state_path.exists() else set()
    current = {k for ln in lines for k in ln.keys}
    for ln in lines:
        ln.new = bool(ln.keys - seen)
    new = [ln for ln in lines if ln.new]

    def still_ahead(k: str) -> bool:
        venue, _, d, st = k.rsplit("|", 3)
        day = date.fromisoformat(d)
        return venue not in failed and (day > today or (day == today and int(st) >= now_min))
    # war gemeldet, ist jetzt nicht mehr frei (abgelaufene Zeiten und Abruffehler zählen nicht)
    gone = {k for k in seen - current if still_ahead(k)}

    text, html = render_text(lines), render_html(lines)
    if args.html:
        Path(args.html).write_text(html, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(to_json(cfg, now, lines, windows, errors), ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    if args.dry_run:
        print(f"{len(lines)} passende Zeiträume, davon {len(new)} neu; {len(gone)} gemeldete halbe Stunden weggefallen.\n")
        print(text or "Keine freien Plätze in deinen Zeitfenstern.")
    elif new or gone:
        bits = []
        if new:
            bits.append(f"{len(new)} {'neuer freier Zeitraum' if len(new) == 1 else 'neue freie Zeiträume'}")
            if any(ln.red for ln in new):
                bits[-1] += " (2 Std. am Stück dabei)"
        if gone:
            bits.append("Überblick aktualisiert" if new else "Überblick aktualisiert, Plätze weggefallen")
        send_mail("Tennis: " + ", ".join(bits), text, html)
    if errors:
        print("Fehler:\n  " + "\n  ".join(errors), file=sys.stderr)

    if not args.dry_run:
        # aktuelle Slots merken; bei Abruffehlern die alten Slots der Anlage behalten
        keep = {k for k in seen if k.split("|", 1)[0] in failed}
        state_path.write_text(json.dumps(sorted(current | keep)))
    return 1 if errors and not lines else 0


if __name__ == "__main__":
    sys.exit(main())
