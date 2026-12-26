import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.center("CHATGPT STORE")
printer.separator("=")

printer.key_value("Kaffee", "2,50 €")
printer.key_value("Milch", "1,29 €")

printer.key_value(
    "Extra großer Schokokuchen mit Sahne",
    "12,95 €"
)

printer.key_value("Croissant", "1,90 €")

printer.separator()

printer.key_value("Gesamt", "18,64 €")

printer.cut()
printer.close()