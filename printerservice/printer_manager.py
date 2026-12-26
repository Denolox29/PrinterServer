import threading
from contextlib import contextmanager
from pathlib import Path

from escpos.exceptions import Error as EscposError
from receiptprinter import PrinterUnavailableError, ReceiptPrinter

from config import PRINTER_PORT

# Nur ein Druckauftrag gleichzeitig: Der USB-Drucker lässt sich nicht
# zweimal parallel öffnen, die zweite Anfrage wartet hier.
_printer_lock = threading.Lock()


@contextmanager
def get_printer():
    with _printer_lock:
        printer = None
        try:
            printer = ReceiptPrinter(PRINTER_PORT)
            printer.open()
            yield printer
        except (EscposError, OSError) as error:
            # OSError deckt usb.core.USBError und serial.SerialException ab
            raise PrinterUnavailableError(str(error)) from error
        finally:
            if printer is not None:
                printer.close()


def print_receipt(receipt_function, *args, **kwargs):
    with get_printer() as printer:
        receipt_function(printer, *args, **kwargs)


def check_printer() -> bool:
    try:
        with get_printer():
            return True
    except PrinterUnavailableError:
        return False


def get_templates():
    base = Path(__file__).parent / "receipts"
    templates = []

    for file in base.rglob("*.py"):
        if file.name == "__init__.py":
            continue
        template = file.relative_to(base).with_suffix("").as_posix()
        templates.append(template.replace("/", "."))

    return sorted(templates)
