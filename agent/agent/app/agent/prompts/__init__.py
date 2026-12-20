"""Jinja templates for the text mrgr sends to agents.

Built-in templates live in `templates/` next to this module. Set
`MRGR_PROMPTS_DIR` to a directory of your own to customize them: a file there
replaces the built-in file of the same name, everything else falls back to the
built-ins. Templates are re-read when they change, so edits apply to the next
prompt without a restart."""

from __future__ import annotations

import os
import shlex

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import agent.settings as settings

BUILTIN_DIR = os.path.join(os.path.dirname(__file__), "templates")

_env: Environment | None = None
_env_dirs: tuple[str, ...] = ()


def _environment() -> Environment:
    global _env, _env_dirs
    dirs = tuple(d for d in (settings.PROMPTS_DIR, BUILTIN_DIR) if d)
    if _env is None or dirs != _env_dirs:
        _env = Environment(
            loader=FileSystemLoader(list(dirs)),
            # Rendered once per user message, so skip caching: an override file added
            # later must win over an already-loaded built-in without a restart.
            cache_size=0,
            undefined=StrictUndefined,  # a typo in a custom template fails loudly instead of dropping text
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=False,
            autoescape=False,
        )
        _env.filters["shquote"] = shlex.quote  # for building copy-pasteable `mrgr` commands
        _env_dirs = dirs
    return _env


def render(template: str, **context) -> str:
    return _environment().get_template(template).render(**context).strip()


def _layered_environment(extra_dirs: tuple[str, ...]) -> Environment:
    """Like _environment(), with extra override folders searched first (most specific first)."""
    dirs = tuple(d for d in (*extra_dirs, settings.PROMPTS_DIR, BUILTIN_DIR) if d)
    env = Environment(
        loader=FileSystemLoader(list(dirs)),
        cache_size=0,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=False,
        autoescape=False,
    )
    env.filters["shquote"] = shlex.quote
    return env


def render_layered(template: str, extra_dirs: list[str] | tuple[str, ...], **context) -> str:
    """Render with override layers: the first folder of extra_dirs that has the file wins,
    then MRGR_PROMPTS_DIR, then the built-in. Used for team templates (member, team, all teams)."""
    return _layered_environment(tuple(extra_dirs)).get_template(template).render(**context).strip()


def builtin_source(template: str) -> str:
    """The built-in text of a template (empty when there is none)."""
    path = os.path.join(BUILTIN_DIR, template)
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def check_syntax(text: str) -> None:
    """Raise jinja2.TemplateSyntaxError when text doesn't parse."""
    Environment(trim_blocks=True, lstrip_blocks=True).parse(text)
