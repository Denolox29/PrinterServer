import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.text("Normal")


printer.printer.set(width=4, height=5)
printer.text("Normal")
printer.size()

printer.cut()
printer.close()