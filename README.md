# Tennisplatz-Wächter (Prototyp)

Sucht freie Tennisplätze bei Racket-Park TSV Haar und Sport Insel Taufkirchen (Eversports) sowie Tennis Raschke Taufkirchen (eBusy)
in den Zeitfenstern aus `config.json` (eigene Regeln je Anlage, siehe Kommentar in `watcher.py` beim Abgleich) und meldet neue Treffer per E-Mail. Nur Python-Standardbibliothek, Python 3.10+.

    python3 watcher.py --dry-run      # anzeigen, nichts senden
    SMTP_HOST=… SMTP_USER=… SMTP_PASS=… MAIL_TO=… python3 watcher.py

Läuft alle 30 Minuten per GitHub Actions. `state.json` merkt sich, was schon gemeldet wurde.

Buchungsfenster: Racket-Park Haar 15 Tage, Sport Insel 28 Tage, Raschke bis mind. 4 Wochen.

## GitHub Actions

`.github/workflows/watch.yml` startet den Lauf alle 30 Minuten zwischen 6 und 24 Uhr (ca. 1.150 Actions-Minuten im Monat,
private Repos haben 2.000 frei). Benötigte Secrets: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `MAIL_TO`, optional `MAIL_FROM`.
Manuell testen: Actions → „Tennisplätze prüfen“ → Run workflow, mit „Nur anzeigen“.
