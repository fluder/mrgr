from fastapi import HTTPException, status


class UnauthorizedException(HTTPException):
    def __init__(self, message: str = "Unauthorized"):
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=message)


class InvalidFieldsException(HTTPException):
    """The list form of FastAPI's own validation errors, without the refused values (one may be a password)."""

    def __init__(self, reasons: dict[str, str]):
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {"type": "value_error", "loc": ["body", field], "msg": reason}
                for field, reason in reasons.items()
            ],
        )
