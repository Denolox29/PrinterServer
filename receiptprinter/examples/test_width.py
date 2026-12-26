import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.text("12345678901234567890123456789012345678901234567890")
printer.cut()
printer.close()