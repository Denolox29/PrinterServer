# Backup Manager

Ein Container für alles: Backup-Jobs (rsync + Hardlink-Snapshots, Spiegel auf
die Hetzner Storage Box), Zeitpläne, Bon-Drucker und Weboberfläche.

- Weboberfläche: `http://<unraid>:8001/`
- Druck-API (unverändert): `/status`, `/print/test`, `/print/text`, `/print/backup`
- Konfiguration: `/data/config.json` – wird über die Oberfläche gepflegt.
  Daraus entstehen `/data/generated/*` für die Bash-Skripte. Nicht von Hand ändern.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `printerservice/` | FastAPI: Druck-API, Weboberfläche, Zeitplaner (`runner.py`), Konfiguration (`store.py`) |
| `receiptprinter/` | Bibliothek für den Bondrucker (ESC/POS über USB/seriell) |
| `backup-suite/` | Die Bash-Skripte, die das eigentliche Backup machen |
| `unraid-template.xml` | Unraid-Template für den Container |

## Bauen (auf Unraid)

`appdata/printerservice` ist eine Kopie dieses Projektordners (mit `Dockerfile`,
`printerservice/`, `receiptprinter/`, `backup-suite/`). Er ist nur zum Bauen da
und getrennt von `appdata/backup-manager`, wo der Container seine Daten ablegt.

Vom PC aus kopieren (bei Änderungen erneut):

```bash
rsync -av --delete --exclude 'backup-suite/logs' --exclude 'backup-suite/ssh' \
    ~/PrinterServer/ root@unraid:/mnt/user/appdata/printerservice/
```

Dann auf Unraid:

```bash
cd /mnt/user/appdata/printerservice
docker build -t backup-manager .
```

Danach in der Docker-Übersicht beim Container „Edit“ → „Apply“.

## Erste Einrichtung / Umzug von der alten backup-suite

1. Im User-Scripts-Plugin die alten Backup-Skripte **deaktivieren** (sonst laufen sie doppelt).
2. Den alten Container `printerservice` stoppen und löschen (der Drucker kann nur von einem Container benutzt werden).
3. Alte Suite zum Import ablegen:
   ```bash
   mkdir -p /mnt/user/appdata/backup-manager/import
   cp -r /mnt/backup/backup-suite/{jobs,config.sh,ssh} /mnt/user/appdata/backup-manager/import/
   ```
4. Template kopieren und Container anlegen:
   ```bash
   cp unraid-template.xml /boot/config/plugins/dockerMan/templates-user/my-backup-manager.xml
   ```
   Docker → „Add Container“ → Template „backup-manager“ wählen → „Apply“.
5. Beim ersten Start werden Jobs, Storage-Box-Zugangsdaten und SSH-Schlüssel übernommen.
   In der Oberfläche bei jedem Job den Zeitplan eintragen (die alten Zeiten aus User Scripts).
6. Pro Job einmal „Dry-Run“ klicken und das Log prüfen.

Ein erneuter Import passiert nur, wenn `/data/config.json` fehlt.
