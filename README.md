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

## Dashboard (privat, kostenlos über Cloudflare)

Jeder Wächter-Lauf schreibt alle Treffer nach `data.json` (`watcher.py --json`) und schickt sie an einen Cloudflare Worker.
Der Worker zeigt sie nach Passwort-Login als Dashboard (`dashboard/index.html`); die Seite lädt beim Öffnen und beim Zurückkehren in die App den neuesten Stand.
Kostet keine zusätzlichen Actions-Minuten (ein `curl` pro Lauf) und passt in den kostenlosen Cloudflare-Plan.

Einrichten (einmalig, im Cloudflare-Dashboard):

1. Kostenloses Konto auf cloudflare.com anlegen.
2. **Storage & Databases → KV → Create**: Namespace `tennis` anlegen.
3. **Workers & Pages → Create → Worker** („Hello World“), Namen z. B. `tennis`, **Deploy**. Dann **Edit code**, den Inhalt durch `cloudflare/worker.js` ersetzen, **Deploy**.
4. Im Worker unter **Settings → Bindings → Add → KV namespace**: Variablenname `TENNIS`, Namespace `tennis`.
5. Unter **Settings → Variables and Secrets** zwei Secrets anlegen: `PASSWORD` (dein Login) und `UPDATE_KEY` (ein langes Zufallswort).
6. In GitHub unter **Settings → Secrets and variables → Actions**: `DASHBOARD_URL` = Adresse des Workers (z. B. `https://tennis.<name>.workers.dev`), `DASHBOARD_KEY` = derselbe Wert wie `UPDATE_KEY`.

Nach dem nächsten Lauf (oder manuell: Actions → „Tennisplätze prüfen“ → Run workflow) zeigt das Dashboard Daten.

Optional, für den Knopf **Jetzt abfragen** (startet einen Sofort-Lauf ohne Mail, Ergebnis nach ca. 1–2 Minuten, kostet je ca. 1 Actions-Minute, höchstens alle 3 Minuten):

7. GitHub → Profilbild → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   Repository access: **Only select repositories** → `tennis-watcher`. Permissions → Repository permissions → **Actions: Read and write**. Erzeugen und kopieren.
8. Im Worker unter **Settings → Variables and Secrets** ein Secret `GH_TOKEN` mit diesem Token anlegen.

Ohne `GH_TOKEN` lädt der Knopf nur den letzten Stand neu.
Auf dem iPhone in Safari „Zum Home-Bildschirm“ wählen, dann öffnet es sich wie eine App. Der Login bleibt ein Jahr gespeichert.

Änderungen an Seite oder Worker: `dashboard/index.html` bzw. `cloudflare/worker.src.js` bearbeiten und `python3 cloudflare/build.py` ausführen.
