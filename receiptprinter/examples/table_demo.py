import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.title("CHATGPT STORE")

printer.table(
    headers=["Artikel", "Preis"],
    rows=[
        ["Kaffee", "2,50 €"],
        ["Milch", "1,20 €"],
        ["Croissant", "1,90 €"],
        ["Extra großer Schokokuchen mit Sahne", "12,95 €"],
    ],
)

printer.newline()

printer.key_value("Gesamt", "18,55 €")

printer.cut()
printer.close()