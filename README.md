# Backup Manager

Ein Container für alles: Backup-Jobs (rsync + Hardlink-Snapshots, Spiegel auf
die Hetzner Storage Box), Zeitpläne, Bon-Drucker und Weboberfläche.

- Weboberfläche: `http://<unraid>:8001/`
- Druck-API: `/status`, `/print/test`, `/print/text`, `/print/backup`
- Konfiguration: `/data/config.json` – wird über die Oberfläche gepflegt.
  Daraus entstehen `/data/generated/*` für die Bash-Skripte. Nicht von Hand ändern.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `printerservice/` | FastAPI: Druck-API, Weboberfläche, Zeitplaner (`runner.py`), Konfiguration (`store.py`) |
| `receiptprinter/` | Bibliothek für den Bondrucker (ESC/POS über USB/seriell) |
| `backup-suite/` | Die Bash-Skripte, die das eigentliche Backup machen |
| `unraid-template.xml` | Unraid-Template für den Container |

## Einrichtung auf Unraid

1. Template auf den Server kopieren:
   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-backup-manager.xml \
       https://raw.githubusercontent.com/Denolox29/PrinterServer/main/unraid-template.xml
   ```
2. Docker → „Add Container“ → Template „backup-manager“ wählen → „Apply“.
3. SSH-Schlüssel für die Storage Box nach `/mnt/user/appdata/backup-manager/ssh/` legen
   und unter „Einstellungen“ Host, Benutzer und Schlüssel eintragen.
4. Backups anlegen, pro Backup einmal „Testlauf“ klicken und das Ergebnis prüfen.

Die Weboberfläche hat keine Anmeldung: den Port nicht ins Internet freigeben.

## Updates

GitHub baut nach jedem Push auf `main` das Image `ghcr.io/denolox29/printerserver:latest`.
Danach in Unraid beim Container auf „Update“ klicken. Die Daten in `/data` bleiben erhalten.

## Tests

```bash
docker build -t backup-manager .
docker run --rm -v "$PWD":/src:ro -w /src backup-manager python -m unittest discover tests
```

## Icon und Schrift

[Backup Icons erstellt von DinosoftLabs - Flaticon](https://www.flaticon.com/de/kostenlose-icons/backup)

Schrift: [Atkinson Hyperlegible Next](https://github.com/googlefonts/atkinson-hyperlegible-next), SIL Open Font License 1.1 (`printerservice/static/fonts/OFL.txt`)
