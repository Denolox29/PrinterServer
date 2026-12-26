def print_receipt(printer):
    printer.title("Printer Service")
    printer.text("Testdruck aus test-Vorlage")
    printer.separator()
    printer.text("API-Druck erfolgreich")
    printer.cut()
