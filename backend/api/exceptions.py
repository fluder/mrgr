from fastapi import HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute


class UnauthorizedException(HTTPException):
    def __init__(self, message: str = "Unauthorized"):
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=message)


class InvalidFieldsException(HTTPException):
    """The list form of FastAPI's own validation errors, without the refused values (one may be a password)."""

    def __init__(self, reasons: dict[str, str], code: str = "value_error"):
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {"type": code, "loc": ["body", field], "msg": reason}
                for field, reason in reasons.items()
            ],
        )


class NoInputEchoRoute(APIRoute):
    """FastAPI's validation errors send the sent values back; here they may be a password, a token or an email."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as e:
                detail = [{"type": x["type"], "loc": x["loc"], "msg": x["msg"]} for x in e.errors()]
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)

        return handle
