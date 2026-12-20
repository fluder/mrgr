import os

from pydantic import BaseModel, model_validator


class FileEntry(BaseModel):
    path: str
    name: str = ""
    sys_path: str = ""  # real path on disk; empty for virtual entries (e.g. vault roots)
    is_dir: bool
    is_empty: bool = False
    modified_at: float

    @model_validator(mode="after")
    def _derive_name(self) -> "FileEntry":
        # name is always the basename of path, never trusted from input
        self.name = os.path.basename(self.path.rstrip("/"))
        return self
