import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.title("CHATGPT STORE")

printer.section("Getränke")

printer.key_value("Kaffee", "2,50 €")
printer.key_value("Latte Macchiato", "3,90 €")

printer.section("Kuchen")

printer.key_value("Apfelkuchen", "2,80 €")
printer.key_value("Käsekuchen", "3,20 €")

printer.cut()
printer.close()