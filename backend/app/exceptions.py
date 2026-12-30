class DomainError(Exception):
    pass


class NotFound(DomainError):
    pass


class Forbidden(DomainError):
    pass


class ConflictUpdate(DomainError):
    pass


class InvalidFields(DomainError):
    """Refused input: field name -> the reason, a sentence for the user; the code tells a page which rule it was."""

    def __init__(self, reasons: dict[str, str], code: str = "value_error"):
        super().__init__(" ".join(reasons.values()))
        self.reasons = reasons
        self.code = code
