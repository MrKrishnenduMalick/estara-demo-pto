class Problem(Exception):
    """An error whose message is safe to show to the user."""

    def __init__(self, status: int, message: str, **extra: object) -> None:
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra
