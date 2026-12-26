import textwrap
from .base import BasePrinter


class TextMixin(BasePrinter):

    def wrap_text(
        self,
        text: str,
        width: int | None = None
    ) -> list[str]:
        """
        Bricht einen Text automatisch um.
        """

        if width is None:
            width = self.characters_per_line

        return textwrap.wrap(
            str(text),
            width=width,
            break_long_words=False,
            break_on_hyphens=False,
        )