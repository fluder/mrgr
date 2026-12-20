from typing import Literal

from pydantic import BaseModel


class ReadFileSchema(BaseModel):
    type: Literal["read_file"] = "read_file"
    path: str


class DeleteFileSchema(BaseModel):
    type: Literal["delete_file"] = "delete_file"
    path: str


class RenameFileSchema(BaseModel):
    type: Literal["rename_file"] = "rename_file"
    path: str
    new_name: str


class WriteFileSchema(BaseModel):
    type: Literal["write_file"] = "write_file"
    path: str
    content: str


class CreateFolderSchema(BaseModel):
    type: Literal["create_folder"] = "create_folder"
    path: str


class FindDefinitionSchema(BaseModel):
    type: Literal["find_definition"] = "find_definition"
    symbol: str
    file: str
    line: int
    col: int


class WatchEventChangeSchema(BaseModel):
    path: str
    change_type: str  # "added" | "modified" | "deleted"
    is_dir: bool
    is_empty: bool = False


class WatchEventSchema(BaseModel):
    type: Literal["watch_event"] = "watch_event"
    session_id: str = ""
    modified_at: float  # Unix timestamp
    changes: list[WatchEventChangeSchema]


class UpdateWatchSchema(BaseModel):
    type: Literal["update_watch"] = "update_watch"
    paths: list[str] = []


class ListDirSchema(BaseModel):
    type: Literal["list_dir"] = "list_dir"
    path: str


class ListDirEntrySchema(BaseModel):
    path: str
    is_dir: bool
    is_empty: bool = False
    modified_at: float


class ListDirResponseSchema(BaseModel):
    entries: list[ListDirEntrySchema]
