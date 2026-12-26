from typing import Any

from .profile import PrinterProfile


class BasePrinter:
    """
    Base class for all mixins.

    These attributes are initialized by ReceiptPrinter.
    """

    printer: Any
    profile: PrinterProfile
    paper_width: int
    characters_per_line: int