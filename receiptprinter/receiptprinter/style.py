class StyleMixin:
    """Text style helpers."""
    

    def bold(self, enabled: bool = True) -> None:
        """Enable or disable bold text."""

        self.printer.set(bold=enabled)

    def underline(self, enabled: bool = True) -> None:
        """Enable or disable underlined text."""

        self.printer.set(underline=enabled)

    def invert(self, enabled: bool = True) -> None:
        """Enable or disable inverted colors."""

        self.printer.set(invert=enabled)

    def size(
        self,
        width: int = 1,
        height: int = 1,
    ) -> None:
        """Set text size."""

        self.printer.set(
            width=width,
            height=height,
        )

    def reset_style(self) -> None:
        """Restore the default text style."""

        self.printer.set(
            bold=False,
            underline=False,
            invert=False,
            width=1,
            height=1,
            align="left",
        )