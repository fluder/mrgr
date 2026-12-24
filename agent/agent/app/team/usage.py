"""Token usage of team members' turns: one record per turn (raw, per-day jsonl) and aggregates per
member, task and requester (today + total) that the UI gets with the team."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

FIELDS = ("input", "output", "cache_read", "cache_write", "total")


class Guardrails(BaseModel):
    """Tokens (estimated, chars / 4) of the text mrgr itself injects into member sessions, by kind:
    seed, reminder, reflection, note_request, rounds_limit, draft, send_reminder, wrapper, mid_turn, system. Counted once
    when injected (not the re-send cost of later calls); message bodies of people/members excluded."""
    total: int = 0
    by_kind: dict[str, int] = Field(default_factory=dict)

    def add(self, by_kind: dict) -> None:
        for kind, n in (by_kind or {}).items():
            if n:
                self.by_kind[kind] = self.by_kind.get(kind, 0) + int(n)
                self.total += int(n)


class Tokens(BaseModel):
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    total: int = 0
    turns: int = 0
    estimated_turns: int = 0  # turns whose harness reported no usage (chars / 4)
    guardrails: Guardrails = Field(default_factory=Guardrails)  # mrgr's own injected text in these turns

    # The two counters the budget limits (not stored; the UI derives them the same way): cached =
    # tokens read from the prompt cache; non-cached = everything else (input, output, cache writes;
    # estimated turns count fully here).
    @property
    def cached(self) -> int:
        return self.cache_read

    @property
    def non_cached(self) -> int:
        return max(0, self.total - self.cache_read)

    def add(self, record: dict) -> None:
        for f in FIELDS:
            setattr(self, f, getattr(self, f) + int(record.get(f) or 0))
        self.turns += 1
        self.estimated_turns += 1 if record.get("estimated") else 0
        self.guardrails.add(record.get("guardrails"))


class Meter(BaseModel):
    today: Tokens = Field(default_factory=Tokens)
    total: Tokens = Field(default_factory=Tokens)


class TeamUsage(BaseModel):
    day: str = ""  # UTC date the `today` meters are for
    by_member: dict[str, Meter] = Field(default_factory=dict)
    by_task: dict[str, Meter] = Field(default_factory=dict)        # "" = no active task
    by_requester: dict[str, Meter] = Field(default_factory=dict)   # user | tg:<id> | project:<key> | member id | mrgr
    by_member_kind: dict[str, Meter] = Field(default_factory=dict) # "<member id>:talker" | "<member id>:doer"
    # Per task, by part: a doer item id | "talker:<member id>" | "doer:<member id>" (a doer turn of no
    # item); totals only, never pruned (outlives the queue's finished items and the task's close).
    by_task_parts: dict[str, dict[str, Tokens]] = Field(default_factory=dict)
    budget_notes: list[str] = Field(default_factory=list)  # "<day>|<budget>|<warn|reached|told>": budget notes sent

    def add(self, record: dict) -> None:
        """record: {at (ISO), member, task, requester, kind (talker | doer; none = talker), item (doer:
        its queue item, "" = none), input, output, cache_read, cache_write, total, estimated,
        guardrails{kind: tokens}}."""
        day = (record.get("at") or "")[:10]
        if day and day != self.day:
            if day < self.day:
                day = ""  # a late record from an earlier day: totals only
            else:
                self.day = day
                for group in (self.by_member, self.by_task, self.by_requester, self.by_member_kind):
                    for meter in group.values():
                        meter.today = Tokens()
        kind = f"{record.get('member') or ''}:{record.get('kind') or 'talker'}"
        for group, key in ((self.by_member, record.get("member")), (self.by_task, record.get("task")),
                           (self.by_requester, record.get("requester")), (self.by_member_kind, kind)):
            meter = group.setdefault(key or "", Meter())
            meter.total.add(record)
            if day:
                meter.today.add(record)
        if record.get("task"):
            part = record.get("item") or f"{record.get('kind') or 'talker'}:{record.get('member') or ''}"
            self.by_task_parts.setdefault(record["task"], {}).setdefault(part, Tokens()).add(record)


def turn_context(engine, done) -> Optional[dict]:
    """The turn's tokens estimated from the context sizes the harness reported ({growth, cached}), when it
    reported no usage; None when it reported no context size in the turn either (or it's another turn's)."""
    last = getattr(engine, "turn_context_usage", None) if engine is not None and done is not None else None
    return last[1] if last and last[0] == done.event_id else None


def turn_record(at: str, member: str, task: str, requester: str, usage: Optional[dict],
                estimate: tuple[int, int], guardrails: Optional[dict] = None,
                context: Optional[dict] = None) -> dict:
    """The record of one turn. usage: what the harness reported. Without it: context (turn_context), else
    estimate = (input, output) from characters; both stay marked estimated.
    guardrails: tokens of mrgr's injected text in the turn, by kind."""
    if usage:
        values = {f: int(usage.get(f) or 0) for f in FIELDS}
        if not values["total"]:
            values["total"] = values["input"] + values["output"] + values["cache_read"] + values["cache_write"]
        estimated = False
    elif context:
        # The context growth is the turn's new tokens: the answer (its text estimate, at most the growth)
        # and the rest as input; what the model requests re-read is cached.
        growth, cached = int(context.get("growth") or 0), int(context.get("cached") or 0)
        output = min(estimate[1], growth)
        values = {"input": growth - output, "output": output, "cache_read": cached, "cache_write": 0,
                  "total": growth + cached}
        estimated = True
    else:
        values = {"input": estimate[0], "output": estimate[1], "cache_read": 0, "cache_write": 0,
                  "total": estimate[0] + estimate[1]}
        estimated = True
    return {"at": at, "member": member, "task": task, "requester": requester, **values, "estimated": estimated,
            "guardrails": {k: n for k, n in (guardrails or {}).items() if n}}
