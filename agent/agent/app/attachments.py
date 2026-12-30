"""The project's attachment store.

    <local_storage>/<project hash>/attachments/
        <message-id>/<filename>     the original file, never edited
        .uploads/<id>/<filename>    uploaded, not sent yet
        .meta/<id>.json             {"attachment": Attachment, "uploading": bool, "received": int}

A file is uploaded (UI: begin/append/finish; members: `mrgr msg send --file`; Telegram: a
download) into `.uploads`, and moves to its message's folder when the message is sent. Sending
an attachment that already belongs to a message (forwarding) reuses that file: no new copy.
Members get a read-only copy in their own working folder (`inbox/<message-id>/<name>`), never
in a task folder.
"""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import re
import shutil
import threading
import uuid
from typing import Optional

from agent.shared.types import IMAGE_MIMES, Attachment
from agent.app.team import storage

MAX_FILE_BYTES = 20 * 1024 * 1024   # Telegram bot download limit
MAX_FILES = 10                      # per message
INLINE_MAX_PX = 1500                # long side of the inline copy an agent sees
THUMB_MAX_PX = 320
READ_PIECE = 4 * 1024 * 1024        # largest piece read_attachment returns
_FALLBACK_INLINE_BYTES = 5 * 1024 * 1024  # without Pillow: originals up to this size go inline
_ID = re.compile(r"^[a-f0-9]{8,32}$")


class AttachmentError(ValueError):
    """A short human-readable refusal (too big, too many, unknown id)."""


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MB"


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def safe_name(name: str) -> str:
    """A plain file name: no folders, no control characters or line breaks, no leading dot."""
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029/]", "", name).strip().lstrip(".").strip()
    return name[:200] or "file"


def sniff_image(head: bytes) -> Optional[str]:
    """The image type by its first bytes (the given mime/extension isn't trusted for images)."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _check_size(size: int) -> None:
    if size > MAX_FILE_BYTES:
        raise AttachmentError(f"file too big ({human_size(size)}); max {_mb(MAX_FILE_BYTES)} per file")


def check_count(n: int) -> None:
    if n > MAX_FILES:
        raise AttachmentError(f"too many files ({n}); max {MAX_FILES} per message")


def store_root(location: str) -> str:
    return os.path.join(os.path.dirname(storage.project_root(location)), "attachments")


_stores: dict[str, "AttachmentStore"] = {}


def store_for(location: str) -> "AttachmentStore":
    root = store_root(location)
    store = _stores.get(root)
    if store is None:
        store = _stores[root] = AttachmentStore(root)
    return store


class AttachmentStore:
    """Blocking file operations: call them through asyncio.to_thread from async code."""

    def __init__(self, root: str):
        self.root = root
        self._lock = threading.Lock()

    def owner(self, att_id: str) -> str:
        """Who uploaded it ("" for the user in the UI)."""
        return self._read_meta(att_id).get("owner") or ""

    def get(self, att_id: str) -> Attachment:
        return Attachment(**self._read_meta(att_id)["attachment"])

    def file_path(self, att: Attachment) -> str:
        if att.path:
            return os.path.join(self.root, att.path)
        return os.path.join(self.root, ".uploads", att.id, att.name)

    # -- upload ----------------------------------------------------------------------------

    def begin(self, name: str, mime: str = "", size: int = 0, owner: str = "") -> Attachment:
        size = int(size or 0)
        if size < 0:
            raise AttachmentError("bad size")
        _check_size(size)
        name = safe_name(name)
        mime = (mime or "").strip().lower() or mimetypes.guess_type(name)[0] or "application/octet-stream"
        att = Attachment(id=uuid.uuid4().hex[:16], name=name, mime=mime, size=size)
        path = self.file_path(att)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").close()
        self._write_meta({"attachment": att.model_dump(), "uploading": True, "received": 0, "owner": owner})
        return att

    def append(self, att_id: str, data_b64: str) -> int:
        """Add the next piece of an upload; returns the bytes received so far."""
        with self._lock:
            meta = self._read_meta(att_id)
            if not meta.get("uploading"):
                raise AttachmentError("this upload is already finished")
            data = base64.b64decode(data_b64 or "", validate=True)
            received = int(meta.get("received") or 0) + len(data)
            if received > meta["attachment"]["size"]:
                raise AttachmentError("more data than the announced size")
            with open(self.file_path(Attachment(**meta["attachment"])), "ab") as f:
                f.write(data)
            meta["received"] = received
            self._write_meta(meta)
            return received

    def finish(self, att_id: str) -> Attachment:
        with self._lock:
            meta = self._read_meta(att_id)
            att = Attachment(**meta["attachment"])
            if not meta.get("uploading"):
                return att
            received = int(meta.get("received") or 0)
            if received != att.size:
                raise AttachmentError(f"upload incomplete ({received} of {att.size} bytes)")
            with open(self.file_path(att), "rb") as f:
                sniffed = sniff_image(f.read(16))
            if sniffed:
                att.mime, att.image = sniffed, True
            else:
                att.image = False
                if att.mime in IMAGE_MIMES:  # says image, isn't one: never handed on as an image
                    att.mime = "application/octet-stream"
            meta["attachment"] = att.model_dump()
            meta["uploading"] = False  # complete; stays in .uploads until a message takes it
            self._write_meta(meta)
            return att

    def add_bytes(self, name: str, data: bytes, mime: str = "", owner: str = "") -> Attachment:
        _check_size(len(data))
        att = self.begin(name, mime, len(data), owner)
        self.append(att.id, base64.b64encode(data).decode("ascii"))
        return self.finish(att.id)

    def add_file(self, src: str, name: str = "", mime: str = "", owner: str = "") -> Attachment:
        if not os.path.isfile(src):
            raise AttachmentError(f"no such file: {src}")
        size = os.path.getsize(src)
        _check_size(size)
        att = self.begin(name or os.path.basename(src), mime, size, owner)
        shutil.copyfile(src, self.file_path(att))
        with self._lock:
            meta = self._read_meta(att.id)
            meta["received"] = size
            self._write_meta(meta)
        return self.finish(att.id)

    # -- messages --------------------------------------------------------------------------

    def attach(self, att_ids: list[str], message_id: str) -> list[Attachment]:
        """The files of a message being sent: uploads move into `<message-id>/`; files of an
        earlier message (forwarded) stay where they are."""
        ids = list(dict.fromkeys(a for a in (att_ids or []) if a))
        check_count(len(ids))
        out: list[Attachment] = []
        with self._lock:
            metas = [self._read_meta(a) for a in ids]
            for meta in metas:
                if meta.get("uploading"):
                    raise AttachmentError(f"upload of {meta['attachment']['name']} is not finished")
            taken: set[str] = set()
            for meta in metas:
                att = Attachment(**meta["attachment"])
                if not att.path:
                    name = _unique(att.name, taken)
                    src = self.file_path(att)
                    att.path = f"{storage.safe_id(message_id)}/{name}"
                    dest = os.path.join(self.root, att.path)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(src, dest)
                    shutil.rmtree(os.path.dirname(src), ignore_errors=True)
                    meta["attachment"] = att.model_dump()
                    self._write_meta(meta)
                taken.add(os.path.basename(att.path))
                out.append(att)
        return out

    def deliver(self, att: Attachment, folder: str, message_id: str, name: str = "") -> str:
        """A read-only copy for a member: `<folder>/inbox/<message-id>/<name>`; returns its path.
        `name`: its name among the files of that folder (`inbox_names`), default its own.
        The message's folder ignores itself (a `.gitignore` of `*`, written before the copy): in a
        worktree the copies are never handed in; the rest of a project's own `inbox/` is."""
        dest_dir = os.path.join(folder, "inbox", storage.safe_id(message_id))
        dest = os.path.join(dest_dir, name or inbox_names([att])[att.id])
        ignore = os.path.join(dest_dir, ".gitignore")
        if not os.path.exists(ignore):
            os.makedirs(dest_dir, exist_ok=True)
            try:
                with open(ignore, "w", encoding="utf-8") as f:
                    f.write("*\n")
            except OSError:  # an empty one would let the next copy through
                if os.path.exists(ignore):
                    os.remove(ignore)
                raise
        if not os.path.exists(dest):
            tmp = os.path.join(dest_dir, f".{uuid.uuid4().hex}.part")  # two copies at once: each its own
            try:
                shutil.copyfile(self.file_path(att), tmp)
                os.chmod(tmp, 0o444)
                os.replace(tmp, dest)
            except OSError:
                if os.path.exists(tmp):
                    os.remove(tmp)
                raise
        return dest

    # -- reading ---------------------------------------------------------------------------

    def read(self, att_id: str, offset: int = 0, length: int = READ_PIECE) -> dict:
        att = self.get(att_id)
        offset = max(0, int(offset or 0))
        length = min(max(1, int(length or READ_PIECE)), READ_PIECE)
        with open(self.file_path(att), "rb") as f:
            f.seek(offset)
            data = f.read(length)
        return {"data": base64.b64encode(data).decode("ascii"), "offset": offset, "size": att.size,
                "mime": att.mime, "name": att.name}

    def thumbnail(self, att_id: str, max_px: int = THUMB_MAX_PX) -> dict:
        att = self.get(att_id)
        if not att.image:
            raise AttachmentError(f"{att.name} is not an image")
        scaled = self.scaled_image(att, max(16, min(int(max_px or THUMB_MAX_PX), INLINE_MAX_PX)))
        if scaled is None:
            raise AttachmentError(f"no thumbnail for {att.name}")
        data, mime = scaled
        return {"data": base64.b64encode(data).decode("ascii"), "mime": mime}

    def scaled_image(self, att: Attachment, max_px: int = INLINE_MAX_PX) -> Optional[tuple[bytes, str]]:
        return scale_image(self.file_path(att), att, max_px) if att.image else None

    # -- metadata --------------------------------------------------------------------------

    def _meta_path(self, att_id: str) -> str:
        if not _ID.match(att_id or ""):
            raise AttachmentError(f"unknown attachment {att_id!r}")
        return os.path.join(self.root, ".meta", f"{att_id}.json")

    def _read_meta(self, att_id: str) -> dict:
        path = self._meta_path(att_id)
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            raise AttachmentError(f"unknown attachment {att_id!r}") from None

    def _write_meta(self, meta: dict) -> None:
        storage.write_json(self._meta_path(meta["attachment"]["id"]), meta)


def scale_image(path: str, att: Attachment, max_px: int = INLINE_MAX_PX) -> Optional[tuple[bytes, str]]:
    """The image with its long side at most max_px (the original when it is smaller, or when it
    can't be decoded but is small enough to send as it is); None if not usable."""
    if not att.image:
        return None
    with open(path, "rb") as f:
        raw = f.read()
    try:
        from PIL import Image, ImageOps  # optional: without it, small originals still go
    except ImportError:
        return (raw, att.mime) if len(raw) <= _FALLBACK_INLINE_BYTES else None
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if max(img.size) <= max_px and att.mime != "image/gif" and len(raw) <= _FALLBACK_INLINE_BYTES:
                return raw, att.mime
            img.seek(0)
            frame = img.convert("RGBA") if img.mode in ("P", "LA", "RGBA") else img.convert("RGB")
            frame.thumbnail((max_px, max_px))
            try:  # the copy is saved without the camera's turn mark: turn its pixels instead
                frame = ImageOps.exif_transpose(frame)
            except Exception:
                pass  # broken EXIF: the copy stays unturned
            out = io.BytesIO()
            if frame.mode == "RGBA":
                frame.save(out, "PNG", optimize=True)
                return out.getvalue(), "image/png"
            frame.save(out, "JPEG", quality=85)
            return out.getvalue(), "image/jpeg"
    except Exception:
        return (raw, att.mime) if len(raw) <= _FALLBACK_INLINE_BYTES else None


def inbox_names(atts: list[Attachment]) -> dict[str, str]:
    """Attachment id -> its name in the inbox folder of the message (or item) with these files.
    Forwarded files can have equal names. Give the whole list in its order: files added at its
    end don't change the names before them."""
    names: dict[str, str] = {}
    for att in atts:
        if att.id not in names:
            names[att.id] = _unique(os.path.basename(att.path) or att.name, set(names.values()))
    return names


def prompt_file_list(files, inline: set[str]) -> list[dict]:
    """Template rows (attachments.md.j2) for PromptFile-like items (.attachment, .path)."""
    return [{"path": f.path, "name": f.attachment.name, "mime": f.attachment.mime,
             "size": human_size(f.attachment.size), "inline": f.attachment.id in inline} for f in files]


async def inline_images(engine, files) -> tuple[list[tuple[str, str]], set[str]]:
    """(base64, mime) of the image files for an agent that takes images, and their ids."""
    import asyncio
    if not getattr(engine, "supports_images", False):
        return [], set()
    images, ids = [], set()
    for f in files:
        if not f.attachment.image:
            continue
        try:
            scaled = await asyncio.to_thread(scale_image, f.path, f.attachment)
        except OSError:
            scaled = None
        if scaled is not None:
            images.append((base64.b64encode(scaled[0]).decode("ascii"), scaled[1]))
            ids.add(f.attachment.id)
    return images, ids


def _unique(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    stem, ext = os.path.splitext(name)
    n = 2
    while f"{stem} ({n}){ext}" in taken:
        n += 1
    return f"{stem} ({n}){ext}"
