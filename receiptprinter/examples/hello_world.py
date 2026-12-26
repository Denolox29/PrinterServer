import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.text("Hallo Welt!")
printer.newline()
printer.text("Die neue 0.1.0 Bibliothek funktioniert!")

printer.cut()
printer.close()