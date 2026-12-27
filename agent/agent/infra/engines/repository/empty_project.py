"""Addresses of projects started empty, without an external repository."""
from __future__ import annotations

import re
import uuid

_SCHEME = "mrgr://"


def empty_project_url(name: str) -> str:
    """A new address for an empty project. The id keeps two projects of the same name apart; the
    name is the last part, as in the address of any repository (other signs become "-")."""
    if not any(c.isalnum() for c in name):
        raise ValueError("Give the project a name with at least one letter or digit")
    path_name = re.sub(r"[^\w.~%+-]+", "-", name.strip()).strip("-")
    return f"{_SCHEME}project/{uuid.uuid4()}/{path_name}"


def is_empty_project_url(url: str) -> bool:
    return url.startswith(_SCHEME)
