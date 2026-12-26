"""
Backup-Bon. Aussehen kommt aus der Quittungs-Einstellung der Weboberfläche
(store.ReceiptConfig), damit Vorschau und Druck identisch sind.
"""

import store


def is_failed(backup) -> bool:
    return backup.status != "Erfolgreich"


def _key_value(printer, label: str, value: str) -> None:
    # Passt Label + Wert nicht in eine Zeile (z. B. lange Pfade):
    # Label in eine Zeile, Wert rechtsbündig umbrochen darunter.
    if len(label) + len(value) + 1 <= printer.characters_per_line:
        printer.key_value(label, value)
        return
    printer.text(label)
    for line in printer.wrap_text(value) or [value]:
        printer.text(line, align="right")


def print_receipt(printer, backup, receipt=None):
    cfg = receipt or store.load_config().receipt
    failed = is_failed(backup)

    title = cfg.title_remote if backup.backup_type == "remote" else cfg.title_local
    if title:
        printer.title(title)

    if cfg.show_job_name:
        printer.center(backup.job)

    printer.separator("=")

    if failed and cfg.failure_banner:
        # Volle Zeile invertiert = schwarzer Balken, gut sichtbar
        printer.invert(True)
        printer.bold(True)
        printer.center(cfg.failure_banner)
        printer.bold(False)
        printer.invert(False)
        printer.newline()

    for field in (cfg.failure_fields if failed else cfg.success_fields):
        if not field.enabled:
            continue
        value = str(getattr(backup, field.key, "") or "")
        if field.hide_if_empty and value in ("", "0"):
            continue
        _key_value(printer, field.label, value)

    if failed and cfg.show_error and backup.error:
        printer.newline()
        for line in printer.wrap_text(backup.error):
            printer.text(line)

    if cfg.footer.strip():
        printer.newline()
        for raw in cfg.footer.splitlines():
            for line in printer.wrap_text(raw) or [""]:
                printer.center(line)

    if cfg.feed_lines:
        printer.newline(cfg.feed_lines)

    printer.cut(cfg.cut)
