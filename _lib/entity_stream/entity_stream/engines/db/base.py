from typing import AsyncGenerator, Dict, Optional, Tuple


class CDCEngine:
    def set_resume_token(self, resume_token: str):
        self.resume_token = resume_token

    async def __aenter__(self) -> "CDCEngine":
        raise NotImplementedError()

    async def __aexit__(self, exc_type, exc: Optional[BaseException], tb) -> None:
        raise NotImplementedError()

    async def events(self) -> AsyncGenerator[Tuple[str, Dict, Optional[str]], None]:
        raise NotImplementedError()
        yield
