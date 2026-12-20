from pydantic import BaseModel

IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})


class Attachment(BaseModel):
    """A file attached to a team message or a prompt. The bytes live
    in the project's attachment store (agent/app/attachments.py); `path` is relative to it."""
    id: str
    name: str
    mime: str = "application/octet-stream"
    size: int = 0
    image: bool = False   # png/jpeg/gif/webp: thumbnail and inline image for the agent
    path: str = ""        # in the store: "<message-id>/<name>" ("" while only uploaded)
