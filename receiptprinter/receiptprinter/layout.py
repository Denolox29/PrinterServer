from .base import BasePrinter
class LayoutMixin(BasePrinter):

    def separator(self, char: str = "-") -> None:
        """Druckt eine Trennlinie."""

        self.text(char * self.characters_per_line)

    def center(self, text: str) -> None:
        self.text(text, align="center")

    def left(self, text: str) -> None:
        self.text(text, align="left")

    def right(self, text: str) -> None:
        self.text(text, align="right")

    def align(
        self,
        text: str,
        mode: str = "left",
    ) -> str:
        """
        Return aligned text.
        """

        text = str(text)
        mode = mode.lower()

        if mode == "left":
            return text

        if mode == "center":
            return text.center(self.characters_per_line)

        if mode == "right":
            return text.rjust(self.characters_per_line)

        raise ValueError(
            "mode must be 'left', 'center' or 'right'."
        )

    def key_value(self, key: str, value: str) -> None:
        """
        Druckt ein Schlüssel-Wert-Paar.

        Lange Schlüssel werden automatisch umgebrochen.
        Der Wert erscheint immer rechts in der letzten Zeile.
        """

        key = str(key)
        value = str(value)

        available = self.characters_per_line - len(value) - 1

        lines = self.wrap_text(key, available)

        if not lines:
            lines = [""]

        for line in lines[:-1]:
            self.text(line)

        last = lines[-1]

        spaces = available - len(last)

        if spaces < 1:
            spaces = 1

        self.text(last + (" " * spaces) + value)

    def title(
        self,
        text: str,
        separator: bool = True,
        spacing: bool = True,
    ) -> None:
        """
        Print a centered title.
        """

        if spacing:
            self.newline()

        self.bold(True)
        self.center(text)
        self.bold(False)

        if separator:
            self.separator("=")

        if spacing:
            self.newline()
            
    def section(
        self,
        text: str,
        separator: str = "-",
        align: str = "center",
        uppercase: bool = True,
        spacing: bool = True,
    ) -> None:
        """
        Print a section heading.
        """

        if spacing:
            self.newline()

        self.separator(separator)

        if uppercase:
            text = text.upper()

        self.text(text, align=align)

        self.separator(separator)

        if spacing:
            self.newline()