"""Questions of a member to the user and the user's answers: fields on the messages they are."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from .telegram import TG, is_human

_MAX_TEXT = 4000    # characters of a question
_MAX_ANSWERS = 5
_MAX_ANSWER = 60    # characters of one answer
_MAX_ADVICE = 200   # characters


class Question(BaseModel):
    """On a member's message to the user: its text is the question."""
    advice: str = ""
    answers: list[str] = Field(default_factory=list)  # short answers to choose from; with an advice the first is the advised one
    stops_work: bool = False      # listed first
    state: str = "open"           # open | answered | withdrawn
    version: int = 1              # goes up when it is changed or opened again; a click names the one it saw


class AnswerTo(BaseModel):
    """On a user's message: the question it answers."""
    id: str
    text: str                     # the question as the user saw it
    state: str = "open"           # of the question when the answer came: only "open" closed it; "changed" = open, but
                                  # its text was not the one the user saw (it stays open)


def checked_text(text: Optional[str]) -> str:
    """The text of a question; raises ValueError if it is too long."""
    text = (text or "").strip()
    if len(text) > _MAX_TEXT:
        raise ValueError(f"a question has at most {_MAX_TEXT} characters, got {len(text)}")
    return text


def new_question(advice: str = "", answers: Optional[list[str]] = None, stops_work: bool = False) -> Question:
    """Raises ValueError for advice or answers that are too long, too many, empty or doubled."""
    advice = (advice or "").strip()
    if len(advice.splitlines()) > 1 or len(advice) > _MAX_ADVICE:
        raise ValueError(f"the advice must be one line of at most {_MAX_ADVICE} characters")
    answers = [(a or "").strip() for a in answers or []]
    if len(answers) > _MAX_ANSWERS:
        raise ValueError(f"at most {_MAX_ANSWERS} answers, got {len(answers)}")
    for a in answers:
        if not a:
            raise ValueError("an answer is empty")
        if len(a.splitlines()) > 1 or len(a) > _MAX_ANSWER:
            raise ValueError(f"an answer must be one line of at most {_MAX_ANSWER} characters: {a[:_MAX_ANSWER]!r}")
        if answers.count(a) > 1:
            raise ValueError(f"the same answer twice: {a!r}")
    return Question(advice=advice, answers=answers, stops_work=stops_work)


class QuestionOps:
    """The questions of a member, via the CLI facade (mixin of ProjectTeam)."""

    async def _ask(self, member_id: str, to: str, text: str, advice: str, answers: list[str], stops_work: bool) -> str:
        """Held as a draft like `send_from_member`. A Telegram person gets it as a plain message."""
        text = checked_text(text)
        if not text:
            raise ValueError("empty question")
        party = self._send_party(member_id, to)
        if not is_human(party):
            raise ValueError("a question goes to the user only: write to a teammate with `mrgr msg send`")
        question = new_question(advice, answers, stops_work)
        if party.startswith(TG):
            text += f"\n\nAdvice: {question.advice}" if question.advice else ""
            text += f"\n\nAnswers: {' / '.join(question.answers)}" if question.answers else ""
            question = None
        return await self._hold_or_send(member_id, party, to, text, False, [], question)

    async def _change_question(self, member_id: str, msg_id: str, text: str, advice: Optional[str],
                               answers: list[str], stops_work: bool) -> str:
        """Changes what is given, the rest stays; an empty advice or one empty answer takes them off."""
        m = self._question(member_id, msg_id)
        q = m.question
        text = checked_text(text)
        if not (text or advice is not None or answers or stops_work):
            raise ValueError("nothing to change: give a text, --advice, --answer or --stops-work")
        if q.state != "open":
            raise ValueError(f"question {m.id} is {q.state}: open it again first with `mrgr msg reopen {m.id}`")
        if text and text != m.text:  # back to a text the user has answered meanwhile
            self._check_no_answer_waits(m, text)
        new = new_question(q.advice if advice is None else advice,
                           q.answers if not answers else [] if answers == [""] else answers, stops_work or q.stops_work)
        self._update_messages({m.id}, text=text or m.text, question=new.model_copy(update={"version": q.version + 1}))
        await self._persist_messages()
        return f"question {m.id} changed"

    async def _withdraw_question(self, member_id: str, msg_id: str) -> str:
        m = self._question(member_id, msg_id)
        if m.question.state != "open":
            return f"question {m.id} was already {m.question.state}: nothing to do"
        self._update_messages({m.id}, question=m.question.model_copy(update={"state": "withdrawn"}))
        await self._persist_messages()
        return f"question {m.id} withdrawn"

    async def _reopen_question(self, member_id: str, msg_id: str) -> str:
        m = self._question(member_id, msg_id)
        if m.question.state == "open":
            return f"question {m.id} is open: nothing to do"
        self._check_no_answer_waits(m, m.text)
        self._update_messages({m.id}, question=m.question.model_copy(update={"state": "open", "version": m.question.version + 1}))
        await self._persist_messages()
        return f"question {m.id} is open again"

    def _check_no_answer_waits(self, question, text: str) -> None:
        """ValueError if an answer to this text of the question waits that the member has not seen yet."""
        shown = self._rt(question.sender).previewed
        if any(m.answer_to is not None and m.answer_to.id == question.id and m.answer_to.text == text
               and m.state in ("queued", "paused") and m.id not in shown for m in self._open_messages()):
            raise ValueError(f"an answer to question {question.id} is waiting for you: it comes with your next messages, read it first")

    def _question(self, member_id: str, msg_id: str):
        """The member's question with this id; ValueError if there is none."""
        m = self._msgs.get((msg_id or "").strip())
        if m is None or m.question is None or m.sender != member_id:
            raise ValueError(f"no question {msg_id!r} of {self._name(member_id)}")
        return m

    def _open_questions(self) -> list:
        """The open questions of all members: those that stop work first, then oldest first."""
        asked = [m for m in self._open_messages() if m.question is not None and m.question.state == "open"]
        return sorted(asked, key=lambda m: (not m.question.stops_work, m.n))

    @staticmethod
    def _answer_line(m, limit: int = 0) -> str:
        """Above an answer, for the member: the question it belongs to (cut to `limit` characters)."""
        a = m.answer_to
        if a is None:
            return ""
        text = " ".join(a.text.split())
        if limit and len(text) > limit:
            text = text[:limit].rstrip() + " …"
        closed = {"withdrawn": " (you withdrew it before this came)",
                  "answered": " (it was answered before this came)",
                  "changed": " (the user saw this text, you changed the question before this came: it stayed open)"}.get(a.state, "")
        return f'answer to your question {a.id}, "{text}"{closed}:\n'
