"""Telegram: people talking to a team member through a Telegram bot, the way the user does in
the member's chat (per project, per member).

A member can get a bot token and the Telegram user ids allowed to use it (project_team.json).
A text from an allowed id to that bot reaches the member's inbox from the party "tg:<id>",
exactly like a message from the user; what the member sends to "tg:<id>" with `mrgr msg send`
goes back through the bot (its final text never does). Anyone else gets their id back.

Projects with a bot are listed in <global teams root>/telegram_projects.json and loaded when the
agent starts, so their bots answer without anyone opening the project.
"""
from __future__ import annotations

import asyncio
import logging
import html
import os
import re
from typing import Optional

import httpx

from . import storage
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

TG = "tg:"
TOKEN_MASK = "*******"
_API = "https://api.telegram.org/bot{token}/{method}"
_POLL_TIMEOUT = 50          # seconds Telegram holds a getUpdates request
_MAX_TEXT = 4000            # Telegram's limit is 4096 characters per message
_ACK_REACTION = "👍"        # ✅ is not among the reactions Telegram allows; also the fallback
_KEEP_MSG_IDS = 1000        # Telegram message ids remembered for reactions (both ways)
# The emoji Telegram allows as reactions (Bot API ReactionTypeEmoji), compared without U+FE0F.
_TG_REACTIONS = frozenset(e.replace("\ufe0f", "") for e in (
    "👍 👎 ❤ 🔥 🥰 👏 😁 🤔 🤯 😱 🤬 😢 🎉 🤩 🤮 💩 🙏 👌 🕊 🤡 🥱 🥴 😍 🐳 ❤‍🔥 🌚 🌭 💯 🤣 ⚡ 🍌 🏆 💔 🤨 😐 🍓 🍾 💋 "
    "🖕 😈 😴 😭 🤓 👻 👨‍💻 👀 🎃 🙈 😇 😨 🤝 ✍ 🤗 🫡 🎅 🎄 ☃ 💅 🤪 🗿 🆒 💘 🙉 🦄 😘 💊 🙊 😎 👾 🤷‍♂ 🤷 🤷‍♀ 😡").split())
_client: Optional[httpx.AsyncClient] = None


def is_human(party: str) -> bool:
    """The user or a Telegram person: someone a member answers, not a teammate."""
    return party == "user" or party.startswith(TG)


class TelegramError(RuntimeError):
    pass


async def _call(token: str, method: str, params: Optional[dict] = None, timeout: float = 30) -> object:
    global _client
    try:
        if _client is None:
            _client = httpx.AsyncClient()
        r = await _client.post(_API.format(token=token, method=method), json=params or {}, timeout=timeout)
        data = r.json()
    except Exception as e:
        # The URL holds the token: never pass on the exception text, which may quote it.
        raise TelegramError(f"Telegram {method}: {type(e).__name__}") from None
    if not data.get("ok"):
        raise TelegramError(f"Telegram {method}: {data.get('error_code')} {data.get('description') or ''}".strip())
    return data.get("result")


_FILE_API = "https://api.telegram.org/file/bot{token}/{path}"
_PHOTO_MAX = 10 * 1024 * 1024  # sendPhoto limit; bigger images go as a document


async def _upload(token: str, method: str, params: dict, field: str, name: str, data: bytes, mime: str) -> object:
    """A Bot API call with one file (multipart): sendPhoto / sendDocument."""
    global _client
    try:
        if _client is None:
            _client = httpx.AsyncClient()
        r = await _client.post(_API.format(token=token, method=method), data={k: str(v) for k, v in params.items()},
                               files={field: (name, data, mime)}, timeout=120)
        result = r.json()
    except Exception as e:
        raise TelegramError(f"Telegram {method}: {type(e).__name__}") from None
    if not result.get("ok"):
        raise TelegramError(f"Telegram {method}: {result.get('error_code')} {result.get('description') or ''}".strip())
    return result.get("result")


async def _download(token: str, file_id: str, limit: int) -> bytes:
    """A file a person sent (getFile, then the file URL); refused over `limit` bytes."""
    global _client
    info = await _call(token, "getFile", {"file_id": file_id}) or {}
    if int(info.get("file_size") or 0) > limit:
        raise TelegramError("file too big")
    try:
        if _client is None:
            _client = httpx.AsyncClient()
        r = await _client.get(_FILE_API.format(token=token, path=info.get("file_path") or ""), timeout=120)
        r.raise_for_status()
    except Exception as e:
        raise TelegramError(f"Telegram download: {type(e).__name__}") from None
    if len(r.content) > limit:
        raise TelegramError("file too big")
    return r.content


def _incoming_file(msg: dict) -> Optional[dict]:
    """The file of a Telegram message: {file_id, name, mime, size}; None for text only."""
    if msg.get("photo"):
        photo = msg["photo"][-1]  # sizes ascending: the largest
        return {"file_id": photo.get("file_id"), "name": f"photo_{photo.get('file_unique_id') or 'image'}.jpg",
                "mime": "image/jpeg", "size": int(photo.get("file_size") or 0)}
    doc = msg.get("document")
    if doc:
        return {"file_id": doc.get("file_id"), "name": doc.get("file_name") or "file",
                "mime": doc.get("mime_type") or "", "size": int(doc.get("file_size") or 0)}
    return None


def tg_emoji(emoji: str) -> str:
    """The reaction as Telegram shows it: the emoji if Telegram allows it, else 👍."""
    plain = emoji.replace("\ufe0f", "")
    return plain if plain in _TG_REACTIONS else _ACK_REACTION


def _parse_ids(value) -> list[int]:
    items = value if isinstance(value, list) else str(value or "").replace(",", " ").split()
    try:
        return list(dict.fromkeys(int(str(i).strip()) for i in items if str(i).strip()))
    except ValueError:
        raise ValueError("Telegram ids are numbers (someone not allowed gets their id from the bot)") from None


class TelegramOps:
    """ProjectTeam's Telegram part. Uses ProjectTeam's `telegram_people` (party -> display name)
    and its private `_telegram` (member id -> {"token", "ids"}) and `_tg_pollers`."""

    # -- configuration (UI) --------------------------------------------------------------

    @ui_exposed
    async def set_telegram(self, member_id: str, token: Optional[str] = None, ids=None) -> None:
        """A member's bot here. token: None or the mask keeps it, "" removes the bot."""
        pm = self._member(member_id)
        cfg = dict(self._telegram.get(member_id) or {"token": "", "ids": []})
        if ids is not None:
            cfg["ids"] = _parse_ids(ids)
        if token is not None and token != TOKEN_MASK:
            token = token.strip()
            if token:
                if any(mid != member_id and c.get("token") == token for mid, c in self._telegram.items()):
                    raise ValueError("another member here already uses this bot")
                await _call(token, "getMe")  # a wrong token fails here, not silently in the poller
            cfg["token"] = token
        if cfg["token"] or cfg["ids"]:
            self._telegram = {**self._telegram, member_id: cfg}
        else:
            self._telegram = {k: v for k, v in self._telegram.items() if k != member_id}
        self._tg_apply(pm)
        await self._persist()
        self._tg_sync()
        await asyncio.to_thread(_register, self._project.managed_repo_url or "",
                                any(c.get("token") for c in self._telegram.values()))

    def _tg_apply(self, pm) -> None:
        cfg = self._telegram.get(pm.member_id) or {}
        pm.telegram_token = TOKEN_MASK if cfg.get("token") else ""
        pm.telegram_ids = list(cfg.get("ids") or [])

    def _tg_people(self, member_id: str) -> list[dict]:
        """The Telegram people who may talk to the member here."""
        cfg = self._telegram.get(member_id) or {}
        if not cfg.get("token"):
            return []
        return [{"address": f"{TG}{i}", "name": self.telegram_people.get(f"{TG}{i}", "")} for i in cfg.get("ids") or []]

    def _tg_name(self, party: str) -> str:
        name = self.telegram_people.get(party)
        return f"{name} ({party})" if name else party

    # -- polling -------------------------------------------------------------------------

    def _tg_sync(self) -> None:
        """One poller per member with a bot here; restarted when its token changes."""
        current = {m.member_id for m in self.members}
        wanted = {mid: c["token"] for mid, c in self._telegram.items() if c.get("token") and mid in current}
        for member_id, (token, task) in list(self._tg_pollers.items()):
            if wanted.get(member_id) != token or task.done():
                task.cancel()
                del self._tg_pollers[member_id]
        for member_id, token in wanted.items():
            if member_id not in self._tg_pollers:
                self._tg_pollers[member_id] = (token, self.create_task(self._tg_poll(member_id, token)))

    async def _tg_poll(self, member_id: str, token: str) -> None:
        offset = None
        while True:
            try:
                params = {"timeout": _POLL_TIMEOUT, "allowed_updates": ["message", "message_reaction"]}
                if offset is not None:
                    params["offset"] = offset
                for update in await _call(token, "getUpdates", params, timeout=_POLL_TIMEOUT + 15) or []:
                    offset = update["update_id"] + 1
                    try:
                        await self._tg_on_update(member_id, token, update)
                    except Exception:
                        logger.warning("telegram: handling an update for %s failed", member_id, exc_info=True)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                # Network, a revoked token, or another process polling the same bot (409).
                logger.warning("telegram: polling the bot of %s failed: %s", member_id, e)
                self._log(member_id, "telegram_error", error=str(e))
                await asyncio.sleep(15)

    async def _tg_on_update(self, member_id: str, token: str, update: dict) -> None:
        if "message_reaction" in update:
            await self._tg_on_reaction(member_id, update["message_reaction"])
            return
        msg = update.get("message") or {}
        sender = msg.get("from") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        from_id = sender.get("id")
        if chat_id is None or from_id is None:
            return
        reply = lambda text: self._tg_reply(token, chat_id, text)
        if from_id not in (self._telegram.get(member_id) or {}).get("ids", []):
            await reply(f"Not authorized. Your id: {from_id}")
            return
        if chat_id != from_id:
            await reply("Write to me in a private chat.")
            return
        party = f"{TG}{from_id}"
        name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")])) or sender.get("username") or ""
        if name and self.telegram_people.get(party) != name:
            self.telegram_people = {**self.telegram_people, party: name}
            await self._persist()
        text = (msg.get("text") or msg.get("caption") or "").strip()
        incoming = _incoming_file(msg)
        if not text and incoming is None:
            await reply("Only text, photos and files are supported.")
            return
        files: list[str] = []
        if incoming is not None:
            from agent.app import attachments as attachments_store
            limit = attachments_store.MAX_FILE_BYTES
            if incoming["size"] > limit:
                await reply(f"Not delivered: the file is too big ({incoming['size'] / 1048576:.1f} MB); max 20 MB.")
                return
            try:
                data = await _download(token, incoming["file_id"], limit)
                att = await asyncio.to_thread(self._attachments().add_bytes, incoming["name"], data,
                                              incoming["mime"], party)
            except TelegramError as e:
                await reply("Not delivered: the file is too big; max 20 MB." if "too big" in str(e)
                            else "Not delivered: the file could not be downloaded, please send it again.")
                return
            files = [att.id]
        try:
            team_msg = await self._human_message(party, member_id, text, files=files)
        except Exception as e:
            await reply(f"Not delivered: {e}")
            return
        if team_msg is not None and msg.get("message_id") is not None:
            self._tg_remember(team_msg.id, msg["message_id"])

    def _tg_remember(self, msg_id: str, tg_id: int) -> None:
        ids = self._tg_msg_ids
        ids[msg_id] = tg_id
        while len(ids) > _KEEP_MSG_IDS:
            del ids[next(iter(ids))]

    async def _tg_on_reaction(self, member_id: str, update: dict) -> None:
        """A Telegram person's reactions changed on a message in the bot's chat: added and taken
        off emoji go the way the user's reactions in the UI go, from 'tg:<id>'."""
        user_id = (update.get("user") or {}).get("id")
        chat_id = (update.get("chat") or {}).get("id")
        if user_id is None or chat_id != user_id or user_id not in (self._telegram.get(member_id) or {}).get("ids", []):
            return  # a group, an anonymous admin or someone not allowed
        party = f"{TG}{user_id}"
        tg_id = update.get("message_id")
        msg = None
        for msg_id, t in self._tg_msg_ids.items():
            m = self._msgs.get(msg_id) if t == tg_id else None
            if m is not None and {m.sender, m.recipient} == {member_id, party}:
                msg = m
                break
        if msg is None:
            logger.info("telegram: reaction of %s on unknown message %s ignored", party, tg_id)
            return
        emojis = lambda key: {r.get("emoji") for r in update.get(key) or [] if r.get("type") == "emoji" and r.get("emoji")}
        old, new = emojis("old_reaction"), emojis("new_reaction")
        for emoji in [*(old - new), *(new - old)]:
            msg = self._msgs.get(msg.id, msg)  # reacting replaces the message object
            if (emoji in new) != any(r.by == party and r.emoji == emoji for r in msg.reactions):
                await self._toggle_reaction(party, msg, emoji)

    @staticmethod
    async def _tg_reply(token: str, chat_id: int, text: str) -> None:
        try:
            await _call(token, "sendMessage", {"chat_id": chat_id, "text": text})
        except Exception as e:
            logger.warning("telegram: reply failed: %s", e)

    # -- member -> Telegram --------------------------------------------------------------

    async def _tg_react(self, member_id: str, msg) -> None:
        """The member's reactions on a message of its Telegram chat, shown on it in Telegram too:
        a bot keeps one reaction per message, so its latest (as Telegram allows it), or none.
        Failures are only logged."""
        tg_id = self._tg_msg_ids.get(msg.id)
        if tg_id is None:
            return  # came before the agent's last start
        msg = self._msgs.get(msg.id, msg)  # reacting replaces the message object
        mine = [r.emoji for r in msg.reactions if r.by == member_id]
        try:
            token, user_id = self._tg_target(member_id, msg.sender if msg.sender.startswith(TG) else msg.recipient)
            await _call(token, "setMessageReaction", {"chat_id": user_id, "message_id": tg_id,
                                                      "reaction": [{"type": "emoji", "emoji": tg_emoji(mine[-1])}] if mine else []})
        except Exception as e:
            logger.warning("telegram: reaction on %s failed: %s", msg.id, e)
            self._log(member_id, "telegram_error", error=str(e))

    def _tg_party(self, to: str) -> str:
        """'tg:<id>' or 'tg:<name>' (a known Telegram person) -> 'tg:<id>'."""
        key = to.strip()[len(TG):].strip().lstrip("@")
        if key.isdigit():
            return f"{TG}{key}"
        for party, name in self.telegram_people.items():
            if name.lower() == key.lower():
                return party
        raise ValueError(f"no Telegram person {to!r}; write to tg:<id>")

    def _tg_target(self, member_id: str, party: str) -> tuple[str, int]:
        """The member's bot token and the person's chat id; refused if they may not talk."""
        cfg = self._telegram.get(member_id) or {}
        if not cfg.get("token"):
            raise ValueError(f"{self._name(member_id)} has no Telegram bot in this project")
        user_id = int(party[len(TG):])
        if user_id not in cfg.get("ids", []):
            raise ValueError(f"{party} may not talk to {self._name(member_id)} (not an allowed Telegram id)")
        return cfg["token"], user_id

    async def _tg_send(self, member_id: str, party: str, text: str, attachments: Optional[list] = None,
                       msg_id: Optional[str] = None) -> None:
        """The text, then each file: images as photos (up to Telegram's 10 MB photo limit), others
        (and bigger images) as documents. The first Telegram message stands for `msg_id` (reactions)."""
        token, user_id = self._tg_target(member_id, party)
        for html_text, plain in _tg_messages(text):
            if html_text is None:
                sent = await _call(token, "sendMessage", {"chat_id": user_id, "text": plain})
            else:
                try:
                    sent = await _call(token, "sendMessage", {"chat_id": user_id, "text": html_text, "parse_mode": "HTML"})
                except TelegramError as e:
                    if "can't parse entities" not in str(e):
                        raise
                    logger.warning("telegram: HTML refused, sent as plain text: %s", e)
                    sent = await _call(token, "sendMessage", {"chat_id": user_id, "text": plain})
            if msg_id and isinstance(sent, dict) and sent.get("message_id") is not None:
                self._tg_remember(msg_id, sent["message_id"])
                msg_id = None
        store = self._attachments() if attachments else None
        for a in attachments or []:
            data = await asyncio.to_thread(_read_bytes, store.file_path(a))
            if a.image and a.mime != "image/gif" and len(data) <= _PHOTO_MAX:
                await _upload(token, "sendPhoto", {"chat_id": user_id}, "photo", a.name, data, a.mime)
            else:
                await _upload(token, "sendDocument", {"chat_id": user_id}, "document", a.name, data, a.mime)


# -- Markdown -> Telegram HTML ----------------------------------------------------------

_FENCE = re.compile(r"^\s*```\s*([\w+#.-]*)\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_KEEP = re.compile(r"`([^`\n]+)`|\[([^\]\n]+)\]\((https?://[^)\s]+)\)|(https?://\S+)")
_BOLD = re.compile(r"\*\*(?!\s)([^*\n<>]+?)(?<!\s)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*(?![\s*])([^*\n<>]+?)(?<![\s*])\*(?![*\w])|(?<!\w)_(?![\s_])([^_\n<>]+?)(?<![\s_])_(?!\w)")
_STRIKE = re.compile(r"~~(?!\s)([^~\n<>]+?)(?<!\s)~~")


def _inline(text: str) -> str:
    """One line: code spans, links, bold, italic, strikethrough; everything else escaped."""
    kept: list[str] = []

    def keep(m: re.Match) -> str:
        if m.group(1) is not None:
            kept.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
        elif m.group(2) is not None:
            kept.append(f'<a href="{html.escape(m.group(3))}">{html.escape(m.group(2), quote=False)}</a>')
        else:
            kept.append(html.escape(m.group(4), quote=False))
        return f"\x00{len(kept) - 1}\x00"

    out = html.escape(_KEEP.sub(keep, text), quote=False)
    out = _BOLD.sub(r"<b>\1</b>", out)
    out = _ITALIC.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", out)
    out = _STRIKE.sub(r"<s>\1</s>", out)
    return re.sub("\x00(\\d+)\x00", lambda m: kept[int(m.group(1))], out)


def _md_blocks(text: str) -> list[tuple[str, str]]:
    """Our Markdown as (Telegram HTML, plain text) blocks: headings become a bold line, tables
    and fenced code a <pre> block, quotes a <blockquote>, list bullets a '•'."""
    lines = text.split("\n")
    blocks: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            j = i + 1
            while j < len(lines) and not _FENCE.match(lines[j]):
                j += 1
            code = "\n".join(lines[i + 1:j])
            lang = f' class="language-{fence.group(1)}"' if fence.group(1) else ""
            blocks.append((f"<pre><code{lang}>{html.escape(code, quote=False)}</code></pre>", code))
            i = j + 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            table = "\n".join(lines[i:j])
            blocks.append((f"<pre>{html.escape(table, quote=False)}</pre>", table))
            i = j
            continue
        if line.lstrip().startswith(">"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith(">"):
                j += 1
            quote = [re.sub(r"^\s*>\s?", "", q) for q in lines[i:j]]
            blocks.append(("<blockquote>" + "\n".join(_inline(q) for q in quote) + "</blockquote>", "\n".join(quote)))
            i = j
            continue
        heading = _HEADING.match(line)
        bullet = _BULLET.match(line)
        if heading:
            blocks.append((f"<b>{_inline(heading.group(1))}</b>", heading.group(1)))
        elif bullet:
            blocks.append((f"{bullet.group(1)}• {_inline(bullet.group(2))}", line))
        else:
            blocks.append((_inline(line), line))
        i += 1
    return blocks


def _tg_messages(text: str) -> list[tuple[Optional[str], str]]:
    """The text as Telegram messages (HTML, plain fallback), split between whole blocks so no tag
    is cut; a single block over the limit goes as plain text pieces (HTML None)."""
    out: list[tuple[Optional[str], str]] = []
    cur_html: list[str] = []
    cur_plain: list[str] = []

    def flush() -> None:
        if cur_html and "\n".join(cur_plain).strip():
            out.append(("\n".join(cur_html), "\n".join(cur_plain)))
        cur_html.clear()
        cur_plain.clear()

    for h, p in _md_blocks(text):
        if len(h) > _MAX_TEXT:
            flush()
            out.extend((None, p[i:i + _MAX_TEXT]) for i in range(0, len(p), _MAX_TEXT))
            continue
        if cur_html and len("\n".join(cur_html)) + 1 + len(h) > _MAX_TEXT:
            flush()
        cur_html.append(h)
        cur_plain.append(p)
    flush()
    return out


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


# -- projects with bots, loaded at agent start ---------------------------------------------

def _registry_file() -> str:
    return os.path.join(storage.global_root(), "telegram_projects.json")


def _register(repo_url: str, on: bool) -> None:
    if not repo_url:
        return
    urls = storage.read_json(_registry_file(), [])
    if on and repo_url not in urls:
        storage.write_json(_registry_file(), [*urls, repo_url])
    elif not on and repo_url in urls:
        storage.write_json(_registry_file(), [u for u in urls if u != repo_url])


async def restore_projects() -> None:
    """Load the projects whose members have bots: their team starts polling."""
    from agent.app.project_catalog import catalog
    for url in await asyncio.to_thread(storage.read_json, _registry_file(), []):
        try:
            await catalog.for_managed_repo(path=None, repo_url=url)
        except Exception:
            logger.warning("telegram: loading project %s failed", url, exc_info=True)
