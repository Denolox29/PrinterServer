import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

lines = printer.wrap_text(
    "Das ist ein sehr langer Text der automatisch umgebrochen werden soll ohne Wörter zu zerschneiden."
)

for line in lines:
    printer.text(line)

printer.cut()
printer.close()