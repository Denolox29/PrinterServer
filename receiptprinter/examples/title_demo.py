import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.title("CHATGPT STORE")

printer.text("Willkommen!")

printer.cut()
printer.close()