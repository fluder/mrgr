"""Timed reminders of a team member: notes that fire on time,
unlike the per-event notes of reminders.py.

- one-off: ``in 2h`` (after a delay) or ``at "2026-11-20 10:00"`` / ``at 10:00`` (a wall-clock time);
- schedule: ``every 30m`` (interval) or ``every "mon-fri 10:00"`` (weekdays at a time).

A due reminder becomes a message from mrgr in the member's inbox and is delivered like any mrgr
message: an idle member is woken, a working one gets it at its turn end. It is skipped while the
member is off, while the budget pauses mrgr's messages, or while its previous firing still waits
in the inbox (no pile-up). Missed runs are not caught up: after a restart a due one-off fires
once (late), a schedule moves on to its next run. Times are stored in UTC; wall-clock specs use
UTC (the time zone is not a team setting)."""
from __future__ import annotations

from common.tracing import traced
import asyncio
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import storage
from .reminders import ReminderChange
from agent.shared.exposure import ui_exposed

NEXT_TEXT = 60          # characters of the next reminder shown in the UI
MIN_INTERVAL = 5 * 60   # seconds, `every <interval>`
MIN_DELAY = 60          # seconds, `in <delay>`
_LOOP_CAP = 60.0        # the scheduler looks at least this often (clock changes, missed wakeups)

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _utcnow() -> datetime:  # not traced: called on its own by the timer loop, trivial
    return datetime.now(timezone.utc)


def _iso(t: Optional[datetime]) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds") if t else ""


def _parse_iso(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def zone(name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip() or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def check_zone(name: str) -> str:
    name = (name or "").strip() or "UTC"
    try:
        ZoneInfo(name)
    except Exception:
        raise ValueError(f"unknown time zone {name!r} (use an IANA name, e.g. UTC or Europe/Berlin)")
    return name


def parse_duration(text: str) -> int:
    """'30m', '2h', '1h30m', '90s', '1d' -> seconds."""
    s = (text or "").strip().lower().replace(" ", "")
    parts = re.findall(r"(\d+)([smhd])", s)
    if not s or not parts or "".join(n + u for n, u in parts) != s:
        raise ValueError(f"can't read the duration {text!r}: use e.g. 30m, 2h, 1h30m, 1d")
    return sum(int(n) * _UNITS[u] for n, u in parts)


def _parse_clock(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", (text or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"can't read the time {text!r}: use HH:MM (24h)")
    return int(m.group(1)), int(m.group(2))


def parse_days(text: str) -> list[int]:
    """'mon-fri', 'mon,wed,fri', 'fri-mon', 'daily' -> sorted weekday numbers (mon=0)."""
    s = (text or "").strip().lower()
    if s in ("daily", "every day", "*"):
        return list(range(7))
    days: set[int] = set()
    for part in s.split(","):
        part = part.strip()
        ends = [p.strip()[:3] for p in part.split("-")]
        if not part or len(ends) > 2 or any(e not in DAYS for e in ends):
            raise ValueError(f"can't read the days {text!r}: use e.g. mon-fri, mon,wed,fri or daily")
        a, b = DAYS.index(ends[0]), DAYS.index(ends[-1])
        i = a
        while True:
            days.add(i)
            if i == b:
                break
            i = (i + 1) % 7
    return sorted(days)


def parse_weekly(text: str) -> tuple[list[int], int, int]:
    """'mon-fri 10:00' -> (days, hour, minute)."""
    parts = (text or "").strip().rsplit(None, 1)
    if len(parts) != 2:
        raise ValueError(f"can't read {text!r}: use '<days> HH:MM', e.g. 'mon-fri 10:00'")
    h, m = _parse_clock(parts[1])
    return parse_days(parts[0]), h, m


def check_every(spec: str) -> str:
    """The timer kind of an `every` spec: "every" (interval) or "weekly"."""
    try:
        seconds = parse_duration(spec)
    except ValueError:
        parse_weekly(spec)  # raises a message about the weekly form if neither fits
        return "weekly"
    if seconds < MIN_INTERVAL:
        raise ValueError(f"the interval must be at least {MIN_INTERVAL // 60}m")
    try:
        _utcnow() + timedelta(seconds=seconds)
    except OverflowError:
        raise ValueError("the interval is too long") from None
    return "every"


def parse_at(text: str, tz: ZoneInfo, now: datetime) -> datetime:
    """'2026-11-20 10:00' or '10:00' (the next such time) in `tz` -> aware datetime."""
    s = (text or "").strip()
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})", s)
    if m:
        h, mi = _parse_clock(m.group(2))
        try:
            day = datetime.strptime(m.group(1), "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"can't read the date {m.group(1)!r}: use YYYY-MM-DD")
        return datetime(day.year, day.month, day.day, h, mi, tzinfo=tz)
    h, mi = _parse_clock(s)
    local = now.astimezone(tz)
    t = local.replace(hour=h, minute=mi, second=0, microsecond=0)
    return t if t > local else t + timedelta(days=1)


def next_weekly(days: list[int], hour: int, minute: int, tz: ZoneInfo, after: datetime) -> datetime:
    local = after.astimezone(tz)
    for i in range(8):
        d = (local + timedelta(days=i)).date()
        if d.weekday() not in days:
            continue
        t = datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz)
        if t > local:
            return t
    raise ValueError("no next run")  # unreachable with at least one day


class Timer(BaseModel):
    id: str
    member: str
    kind: str                  # in | at | every | weekly
    spec: str                  # as written: "2h", "2026-11-20 10:00", "30m", "mon-fri 10:00"
    text: str
    on: bool = True
    next_at: str = ""          # UTC ISO; "" while off
    last_fired_at: str = ""
    last_message: str = ""     # id of the message of its last firing (no pile-up)
    created_at: str = ""
    created_by: str = ""

    def label(self) -> str:
        return {"in": f"in {self.spec}", "at": f"at {self.spec}", "every": f"every {self.spec}",
                "weekly": f"every {self.spec}"}.get(self.kind, self.spec)


class TimerOps:
    """Mixed into ProjectTeam: timed reminders (storage, scheduler, commands)."""

    @ui_exposed
    async def timer_add(self, member_id: str, kind: str, spec: str, text: str, by: str = "") -> Timer:
        self._member(member_id)
        if kind not in ("in", "at", "every"):
            raise ValueError(f"unknown reminder kind {kind!r}")
        spec = " ".join((spec or "").split())
        text = (text or "").strip()
        if not text:
            raise ValueError("the reminder needs a text")
        limit = self._setting("reminder_note_chars", member_id)
        if len(text) > limit:
            raise ValueError(f"the reminder has {len(text)} characters, the limit is {limit}")
        most = self._setting("timers_per_member", member_id)
        if len(self._timers.get(member_id, [])) >= most:
            raise ValueError(f"you have {most} timed reminders already: remove one first")
        now = _utcnow()
        if kind == "every":
            kind = check_every(spec)
        elif kind == "in" and parse_duration(spec) < MIN_DELAY:
            raise ValueError(f"the delay must be at least {MIN_DELAY // 60}m")
        t = Timer(id=uuid.uuid4().hex[:6], member=member_id, kind=kind, spec=spec, text=text,
                  created_at=_iso(now), created_by=by or member_id)
        when = self._timer_next(t, now)
        if when is None:
            raise ValueError(f"{spec!r} is in the past ({self._tz().key})")
        t.next_at = _iso(when)
        self._timers = {**self._timers, member_id: [*self._timers.get(member_id, []), t]}
        await self._save_timers(member_id)
        self._log(member_id, "timer_set", timer=t.id, kind=kind, spec=spec, chars=len(text), by=t.created_by)
        self._arm_timers()
        if t.created_by == member_id:
            await self._timer_confirm(t, "added")
        return t

    @ui_exposed
    async def timer_switch(self, member_id: str, timer_id: str, on: bool) -> Timer:
        t = self._timer(member_id, timer_id)
        changed = t.on != on
        if on:
            when = self._timer_next(t, _utcnow())
            if when is None:
                raise ValueError(f"{t.spec!r} is in the past: add a new reminder instead")
            t.on, t.next_at = True, _iso(when)
        else:
            t.on, t.next_at = False, ""
        await self._save_timers(member_id)
        self._log(member_id, "timer_switch", timer=t.id, on=on)
        self._arm_timers()
        if changed:
            await self._timer_confirm(t, "turned on" if on else "turned off")
        return t

    @ui_exposed
    async def timer_remove(self, member_id: str, timer_id: str) -> None:
        t = self._timer(member_id, timer_id)
        self._timers = {**self._timers, member_id: [x for x in self._timers.get(member_id, []) if x is not t]}
        await self._save_timers(member_id)
        self._log(member_id, "timer_removed", timer=t.id)
        await self._timer_confirm(t, "removed")

    async def _timer_confirm(self, t: Timer, action: str) -> None:
        await self._reminder_confirm(t.member, ReminderChange(
            action=action, by=t.member, type="timed", id=t.id, schedule=t.label(), on=t.on,
            next_at="" if action == "removed" else t.next_at, text=t.text))

    @ui_exposed
    def timer_info(self, t: Timer) -> dict:
        nxt = _parse_iso(t.next_at)
        tz = self._tz()
        return {"id": t.id, "when": t.label(), "text": t.text, "on": t.on,
                "next": nxt.astimezone(tz).strftime("%a %Y-%m-%d %H:%M") + f" {tz.key}" if nxt else "",
                "last_fired_at": t.last_fired_at}

    @ui_exposed
    def timer_list(self, member_id: str) -> list[dict]:
        return [self.timer_info(t) for t in self._timers.get(member_id, [])]

    # -- storage -------------------------------------------------------------------------

    def _timer_file(self, member_id: str) -> str:
        return os.path.join(self._root, "timers", f"{storage.safe_id(member_id)}.json")

    # -- schedule ------------------------------------------------------------------------

    def _timer_next(self, t: Timer, now: datetime) -> Optional[datetime]:
        """The next run counted from `now` (None: a one-off whose time is past)."""
        if t.kind == "in":
            return now + timedelta(seconds=parse_duration(t.spec))
        if t.kind == "every":
            return now + timedelta(seconds=parse_duration(t.spec))
        if t.kind == "weekly":
            days, h, m = parse_weekly(t.spec)
            return next_weekly(days, h, m, self._tz(), now)
        if t.kind == "at":
            when = parse_at(t.spec, self._tz(), now)
            return when if when > now else None
        raise ValueError(f"unknown reminder kind {t.kind!r}")

    async def _timer_loop(self) -> None:
        while True:
            self._timer_wake.clear()
            now = _utcnow()
            nearest: Optional[datetime] = None
            for member_id in list(self._timers):
                for t in list(self._timers.get(member_id, [])):
                    due = _parse_iso(t.next_at) if t.on else None
                    if due is None or not any(x is t for x in self._timers.get(member_id, [])):  # removed meanwhile
                        continue
                    if due <= now:
                        try:
                            await self._fire_timer(t, now)
                        except Exception:
                            # One broken reminder must not stop the others: switch it off.
                            t.on, t.next_at = False, ""
                            self._log(member_id, "timer_error", timer=t.id)
                            await self._save_timers(member_id)
                        due = _parse_iso(t.next_at) if t.on else None
                    if due is not None and (nearest is None or due < nearest):
                        nearest = due
            delay = _LOOP_CAP if nearest is None else min(_LOOP_CAP, max(0.2, (nearest - _utcnow()).total_seconds()))
            try:
                await asyncio.wait_for(self._timer_wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    # -- commands ------------------------------------------------------------------------

    def _timer(self, member_id: str, timer_id: str) -> Timer:
        tid = (timer_id or "").strip().lstrip("#")
        t = next((x for x in self._timers.get(member_id, []) if x.id == tid), None)
        if t is None:
            raise ValueError(f"no timed reminder {timer_id!r} (see `mrgr reminder list`)")
        return t

    async def _load_timers(self) -> None:
        folder = os.path.join(self._root, "timers")
        names = await asyncio.to_thread(lambda: sorted(os.listdir(folder)) if os.path.isdir(folder) else [])
        timers: dict[str, list[Timer]] = {}
        for name in names:
            if not name.endswith(".json"):
                continue
            data = await asyncio.to_thread(storage.read_json, os.path.join(folder, name), {})
            for t in (data.get("timers") or []) if isinstance(data, dict) else []:
                try:
                    t = Timer(**t)
                except Exception:
                    continue
                timers.setdefault(t.member, []).append(t)
        # Missed runs aren't caught up: a schedule due in the past moves on to its next run
        # (a due one-off still fires, late, on the scheduler's first look).
        now = _utcnow()
        for member_id, items in timers.items():
            changed = False
            for t in items:
                due = _parse_iso(t.next_at)
                if t.on and t.kind in ("every", "weekly") and due is not None and due <= now:
                    t.next_at = _iso(self._timer_next(t, now))
                    changed = True
            if changed:
                self._timers = timers
                await self._save_timers(member_id)
        self._timers = timers

    async def _save_timers(self, member_id: str) -> None:
        async with self._store_lock:
            data = {"timers": [t.model_dump() for t in self._timers.get(member_id, [])]}
            await asyncio.to_thread(storage.write_json, self._timer_file(member_id), data)
        self._timers_view()

    def _timers_view(self) -> None:
        """Show each member's next timed reminder in the observable state (ProjectMember.next_reminder_*)."""
        for pm in self.members:
            due = [(d, t) for t in self._timers.get(pm.member_id, []) if t.on and (d := _parse_iso(t.next_at))]
            d, t = min(due, key=lambda x: x[0]) if due else (None, None)
            at, text = (_iso(d), t.text[:NEXT_TEXT]) if t else ("", "")
            if pm.next_reminder_at != at:
                pm.next_reminder_at = at
            if pm.next_reminder_text != text:
                pm.next_reminder_text = text

    def _tz(self) -> ZoneInfo:
        return zone(getattr(self.settings, "timezone", "UTC"))

    def _arm_timers(self) -> None:
        """Start the scheduler (once) and make it look again now."""
        if self._timer_wake is None:
            self._timer_wake = asyncio.Event()
        self._timer_wake.set()
        if self._timer_task is None or self._timer_task.done():
            self._timer_task = self.create_task(self._timer_loop())

    @traced(kind="background")
    async def _fire_timer(self, t: Timer, now: datetime) -> None:
        from .budget import paused
        from .project_team import SYSTEM
        member_id = t.member
        try:
            pm = self._member(member_id)
        except ValueError:
            pm = None
        waiting = any(m.id == t.last_message and m.state == "queued" for m in self._open_messages()) if t.last_message else False
        if pm is None or not pm.on:
            skipped = "member off"
        elif paused(self.budget, SYSTEM):
            skipped = "budget"
        elif waiting:
            skipped = "previous one still waiting"
        else:
            skipped = ""
        if skipped:
            self._log(member_id, "timer_skipped", timer=t.id, reason=skipped)
        else:
            msg = await self._add(sender=SYSTEM, recipient=member_id,
                                  text=f"Reminder {t.id} ({t.label()}): {t.text}")
            t.last_message = msg.id
            t.last_fired_at = _iso(now)
            self._log(member_id, "timer_fired", timer=t.id, message=msg.id)
            self._kick(member_id)
        if t.kind in ("in", "at"):
            t.on, t.next_at = False, ""
        else:
            t.next_at = _iso(self._timer_next(t, now))
        await self._save_timers(member_id)
