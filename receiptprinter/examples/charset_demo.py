import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))


printer.text("ÄÖÜ äöü ß")
printer.text("€")

printer.cut()
printer.close()