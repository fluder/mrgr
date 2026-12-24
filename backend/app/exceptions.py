class DomainError(Exception):
    pass


class NotFound(DomainError):
    pass


class Forbidden(DomainError):
    pass


class ConflictUpdate(DomainError):
    pass


class InvalidFields(DomainError):
    """Refused input: field name -> the reason, a sentence for the user."""

    def __init__(self, reasons: dict[str, str]):
        super().__init__(" ".join(reasons.values()))
        self.reasons = reasons
