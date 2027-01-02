__version__ = "0.2.0"


class DeskError(Exception):
    """Something the user can be told in plain words. `code` lets the screens react to it."""

    def __init__(self, message, code="error", status=400):
        super().__init__(message)
        self.code, self.status = code, status
