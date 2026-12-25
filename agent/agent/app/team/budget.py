"""Daily token budgets of a team: two team limits (cached tokens, non-cached tokens; see usage.Tokens)
and per-requester limits (user, Telegram people; on the total), counted on today's (UTC) usage. At
warn_percent (80% by default) a warning, at 100% new work from that requester (or, for either team
limit, from everyone but the user) waits."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, model_validator

from .usage import TeamUsage

TEAM = "team"  # the key of the team budgets among the per-requester ones
TEAM_CACHED = "team:cached"          # note keys of the two team budgets
TEAM_NON_CACHED = "team:non_cached"


class Budget(BaseModel):
    """Settings; 0 = no limit."""
    daily_limit_cached: int = 0                                  # team, cached tokens per UTC day
    daily_limit_non_cached: int = 0                              # team, non-cached tokens per UTC day
    requester_limits: dict[str, int] = Field(default_factory=dict)  # "user" | "tg:<id>" -> tokens per day
    default_requester_limit: int = 0                             # Telegram people without their own entry
    notify: list[str] = Field(default_factory=list)              # members told besides the user ([] = "lead", else the first on)
    warn_percent: int = 80                                       # share of a limit that warns (budget_warn_percent)

    @model_validator(mode="before")
    @classmethod
    def _split_old_limit(cls, data):
        """An old single team limit (daily_limit X) becomes X for both counters."""
        if isinstance(data, dict) and "daily_limit" in data:
            data = dict(data)
            old = data.pop("daily_limit") or 0
            data.setdefault("daily_limit_cached", old)
            data.setdefault("daily_limit_non_cached", old)
        return data


class BudgetLine(BaseModel):
    limit: int
    used: int
    state: str  # ok | warn | reached


class BudgetStatus(BaseModel):
    day: str = ""
    team_cached: Optional[BudgetLine] = None
    team_non_cached: Optional[BudgetLine] = None
    by_requester: dict[str, BudgetLine] = Field(default_factory=dict)

    def team_lines(self) -> list[tuple[str, BudgetLine]]:
        return [(k, line) for k, line in ((TEAM_CACHED, self.team_cached), (TEAM_NON_CACHED, self.team_non_cached))
                if line is not None]

    def reached(self, key: str) -> bool:
        """TEAM: either team limit is reached."""
        if key == TEAM:
            return any(line.state == "reached" for _, line in self.team_lines())
        line = self.by_requester.get(key)
        return line is not None and line.state == "reached"


def _line(limit: int, used: int, warn_percent: int) -> BudgetLine:
    state = "reached" if used >= limit else "warn" if used * 100 >= warn_percent * limit else "ok"
    return BudgetLine(limit=limit, used=used, state=state)


def requester_limit(budget: Budget, key: str) -> int:
    if key in budget.requester_limits:
        return max(0, int(budget.requester_limits[key] or 0))
    return max(0, int(budget.default_requester_limit or 0)) if key.startswith("tg:") else 0


def status(budget: Budget, usage: TeamUsage, day: str) -> BudgetStatus:
    """Where each limited budget stands today. Meters of another day count as 0 (nothing today yet)."""
    fresh = usage.day == day
    out = BudgetStatus(day=day)
    members = usage.by_member.values() if fresh else []
    if budget.daily_limit_cached > 0:
        out.team_cached = _line(budget.daily_limit_cached, sum(m.today.cached for m in members), budget.warn_percent)
    if budget.daily_limit_non_cached > 0:
        out.team_non_cached = _line(budget.daily_limit_non_cached, sum(m.today.non_cached for m in members),
                                    budget.warn_percent)
    keys = set(budget.requester_limits) | {k for k in usage.by_requester if k.startswith("tg:")}
    for key in sorted(keys):
        limit = requester_limit(budget, key)
        if limit > 0:
            meter = usage.by_requester.get(key)
            out.by_requester[key] = _line(limit, meter.today.total if (meter and fresh) else 0, budget.warn_percent)
    return out


def paused(st: BudgetStatus, sender: str, user: str = "user") -> bool:
    """Whether a message from `sender` waits: the user is never paused (they must be able to steer);
    either team limit pauses everyone else; a requester's limit pauses that requester."""
    if sender == user:
        return False
    return st.reached(TEAM) or st.reached(sender)
