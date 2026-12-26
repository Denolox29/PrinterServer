"""
Vorschau eines Bons ohne Drucker.

Nutzt die echte ReceiptPrinter-Klasse (gleiches Layout, gleiche Umbrüche),
ersetzt aber die python-escpos-Verbindung durch ein "Papier", das Text und
Stil (fett/invertiert) mitschreibt.
"""

from receiptprinter import ReceiptPrinter
from receiptprinter.profiles import PROFILES

from models import BackupRequest


class _Paper:
    def __init__(self):
        self.lines: list[list[dict]] = [[]]
        self.bold = False
        self.invert = False

    def text(self, text: str) -> None:
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i > 0:
                self.lines.append([])
            if part:
                self.lines[-1].append({"t": part, "b": self.bold, "i": self.invert})

    def set(self, **kwargs) -> None:
        if kwargs.get("bold") is not None:
            self.bold = bool(kwargs["bold"])
        if kwargs.get("invert") is not None:
            self.invert = bool(kwargs["invert"])

    def cut(self, mode: str = "PART") -> None:
        if not self.lines[-1]:
            self.lines.pop()
        self.lines.append([{"cut": mode}])
        self.lines.append([])

    def charcode(self, *_):
        pass

    def open(self):
        pass

    def close(self):
        pass


def _preview_printer(profile: str = "generic-80") -> ReceiptPrinter:
    printer = ReceiptPrinter.__new__(ReceiptPrinter)
    printer.profile = PROFILES[profile]
    printer.paper_width = printer.profile.paper_width
    printer.characters_per_line = printer.profile.characters_per_line
    printer.printer = _Paper()
    return printer


def render(receipt_function, *args, **kwargs) -> dict:
    printer = _preview_printer()
    receipt_function(printer, *args, **kwargs)
    lines = printer.printer.lines
    if lines and not lines[-1]:
        lines.pop()
    return {"width": printer.characters_per_line, "lines": lines}


SAMPLES = {
    "local_ok": BackupRequest(
        job="Nextcloud", status="Erfolgreich", backup_type="local",
        source="/mnt/user/Cloud/", destination="/mnt/backup/nextcloud_backup/Cloud",
        start="05.11.2026 01:10:01", end="05.11.2026 01:12:44", duration="00:02:43",
        files_total="2,517 (reg: 736, dir: 1,781)", files_created="12",
        files_deleted="3", files_transferred="15",
        total_size="3.64G", transferred_size="6.30M",
    ),
    "remote_ok": BackupRequest(
        job="Paperless", status="Erfolgreich", backup_type="remote",
        source="/mnt/backup/paperless_backup/Paperless",
        destination="/home/unraid_hdd/paperless_backup",
        start="05.11.2026 02:00:01", end="05.11.2026 02:03:10", duration="00:03:09",
        files_total="8,204", files_created="0", files_deleted="0",
        files_transferred="4", total_size="12.10G", transferred_size="1.02M",
    ),
    "failed": BackupRequest(
        job="MariaDB", status="Fehlgeschlagen (Exit 1)", backup_type="remote",
        error="SSH-Verbindung zu u123456.your-storagebox.de fehlgeschlagen",
        source="/mnt/backup/db_dump/mariadb", destination="/home/mariadb",
        start="05.11.2026 02:10:01", end="05.11.2026 02:10:11", duration="00:00:10",
    ),
}
