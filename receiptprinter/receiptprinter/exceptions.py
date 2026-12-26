class PrinterError(Exception):
    """Basisfehler für alle Druckerfehler."""


class PrinterUnavailableError(PrinterError):
    """Der Drucker ist nicht erreichbar (aus, abgesteckt, belegt)."""
