"""A refusal returned as a normal RPC answer: the CLI prints its plain text and exits 1."""
from __future__ import annotations

from typing import Any

REFUSAL_KEY = "__mrgr_refusal__"


def refusal(text: str) -> dict[str, str]:
    return {REFUSAL_KEY: text}


def refusal_text(result: Any) -> str | None:
    if isinstance(result, dict):
        text = result.get(REFUSAL_KEY)
        if isinstance(text, str):
            return text
    return None
