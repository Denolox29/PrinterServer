class TableMixin:
    """Table helper methods."""

    def table(
        self,
        headers: list[str],
        rows: list[list[str]],
    ) -> None:
        """
        Print a simple two-column table.
        """

        if len(headers) != 2:
            raise ValueError("Exactly two headers are required.")

        header_left = headers[0]
        header_right = headers[1]

        self.key_value(header_left, header_right)
        self.separator()

        for row in rows:

            if len(row) != 2:
                raise ValueError("Each row must contain exactly two columns.")

            self.key_value(row[0], row[1])