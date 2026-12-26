from dataclasses import dataclass


@dataclass(frozen=True)
class PrinterProfile:
    """
    Beschreibt die Eigenschaften eines Druckers.
    """

    name: str
    paper_width: int
    characters_per_line: int
    codepage: str
    default_cut: str = "PART"