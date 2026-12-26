from escpos.printer import Serial, Usb

from .layout import LayoutMixin
from .profiles import PROFILES
from .text import TextMixin
from .style import StyleMixin
from .table import TableMixin


class ReceiptPrinter(
    LayoutMixin,
    TextMixin,
    StyleMixin,
    TableMixin,
):

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        profile: str = "generic-80",
    ) -> None:

        if profile not in PROFILES:
            raise ValueError(f"Unbekanntes Profil: {profile}")

        self.profile = PROFILES[profile]

        self.paper_width = self.profile.paper_width
        self.characters_per_line = self.profile.characters_per_line

        # "usb:0519:0002" -> direct USB via libusb, anything else -> serial port
        if port.lower().startswith("usb:"):
            _, vendor, product = port.split(":")
            self.printer = Usb(
                int(vendor, 16),
                int(product, 16),
                in_ep=0x82,
                out_ep=0x01,
            )
        else:
            self.printer = Serial(
                devfile=port,
                baudrate=baudrate
            )
        self.printer.charcode(self.profile.codepage)

    def text(
        self,
        text: str = "",
        align: str = "left",
        newline: bool = True,
    ) -> None:
        """
        Print text with optional alignment.
        """

        line = self.align(text, align)

        if newline:
            line += "\n"

        self.printer.text(line)

    def newline(self, lines: int = 1) -> None:
        self.printer.text("\n" * lines)

    def cut(self, mode: str = "PART") -> None:
        """
        Cut the paper.

        Args:
            mode: "PART" for a partial cut or "FULL" for a full cut.
        """

        mode = mode.upper()

        if mode not in ("PART", "FULL"):
            raise ValueError(
                "mode must be 'PART' or 'FULL'."
            )

        self.printer.cut(mode=mode)

    def open(self) -> None:
        """Open the connection now instead of on the first print command."""

        self.printer.open()

    def close(self) -> None:
        self.printer.close()