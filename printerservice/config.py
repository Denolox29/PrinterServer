import os

# "usb:<vendor>:<product>" for direct USB, or a serial port like "/dev/ttyUSB0" / "COM3"
PRINTER_PORT = os.getenv("PRINTER_PORT", "usb:0519:0002")
