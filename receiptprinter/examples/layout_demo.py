import os
from receiptprinter import ReceiptPrinter

printer = ReceiptPrinter(os.getenv("PRINTER_PORT", "usb:0519:0002"))

printer.separator()

printer.center("CHATGPT STORE")

printer.separator("=")

printer.left("Links")

printer.center("Mitte")

printer.right("Rechts")

printer.separator()

printer.cut()

printer.close()