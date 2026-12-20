"""The mrgr CLI is pre-allowed for every agent harness.

mrgr's CLI is the team's control plane and enforces its own rules (e.g. no prod deploy from a
worktree), so an agent never needs a person's approval to run it. Two places decide:
- the ACP client (our request_permission), for harnesses that ask it: `is_mrgr_command`, and
  `refusal` says why a line is refused and how to write it;
- the harness itself, for those that decide on their own (Claude's auto-mode classifier, Codex's
  exec policy): `allow_in_config` writes the harness's own allow rule into its home.

Only `mrgr …` command lines count, optionally with plain variables around them (`d=inbox/x; mrgr
… --file=$d/a.png`): anything piped, substituted, redirected or running another command goes
through the usual checks.
"""
import json
import os
import re

from agent.log import claude as logger

COMMAND = "mrgr"
# Shell syntax that would run something besides mrgr (pipes, substitution, redirection, newlines).
_SHELL_META = re.compile(r"[&|`$<>(){}\n\r\\]")
# A variable reference: $name or ${name}; anything else after `$` ($(…), ${x:-…}, $1, $?) is refused.
_VAR = re.compile(r"\$(?:([A-Za-z_][A-Za-z0-9_]*)|\{([A-Za-z_][A-Za-z0-9_]*)\})")
_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
# Names that may be assigned: one letter or lower case. What the shell or mrgr reads (PATH, IFS,
# HOME, MRGR_…) is upper case, and *_proxy would steer mrgr's own connection.
_OWN_NAME = re.compile(r"(?![a-z0-9_]*_proxy$)(?:[A-Za-z]|[a-z][a-z0-9_]*)")

# Claude Code: prefix rules in both syntaxes (`:*` legacy, ` *` current).
CLAUDE_RULES = (f"Bash({COMMAND}:*)", f"Bash({COMMAND} *)")
# Codex: an exec-policy file of its own in ~/.codex/rules/.
CODEX_RULES_FILE = "mrgr.rules"
CODEX_RULES = (
    "# Written by mrgr on every agent start: the mrgr CLI is the team's control plane.\n"
    f'prefix_rule(pattern=["{COMMAND}"], decision="allow")\n'
)


# Why an unquoted shell character is refused, and how to write the line instead.
_NEWLINE = "newline: one mrgr command per call, or join the commands with ; on one line"
_REDIRECT = "redirect (2>&1, >file, <file): not allowed, drop it"
_GROUPING = "( ) { } outside quotes: shell syntax, put the text in quotes or drop the grouping"
_BACKTICK = "backtick or backslash outside quotes: put that text in single quotes"
_META_FIX = {
    "\n": _NEWLINE, "\r": _NEWLINE, "<": _REDIRECT, ">": _REDIRECT, "`": _BACKTICK, "\\": _BACKTICK,
    "(": _GROUPING, ")": _GROUPING, "{": _GROUPING, "}": _GROUPING,
    "|": "pipe: not allowed, drop the | part (the output comes back anyway)",
    "&": "& alone (background): not allowed, join commands with ; or &&",
}


class _Refused(ValueError):
    """The line is not a plain mrgr command; the message says why and how to write it."""


def _parts(cmd: str) -> list[list[tuple[str, list[str]]]]:
    """The command split at unquoted `;` / `&&` into words (raw text, variables it refers to);
    _Refused for any other shell syntax or an open quote."""
    parts: list[list[tuple[str, list[str]]]] = [[]]
    word, refs, quote, i = "", [], "", 0
    while i < len(cmd):
        ch = cmd[i]
        if quote == "'":
            quote = "" if ch == "'" else quote  # all literal
        elif ch == "$":
            m = _VAR.match(cmd, i)
            if not m:
                raise _Refused("$: only $name or ${name} of a variable set earlier on the same line "
                               "(no $(...), $1, $?): write the value literally")
            refs.append(m.group(1) or m.group(2))
            word += m.group(0)
            i = m.end()
            continue
        elif quote == '"':
            if ch in "`\\":
                # still expanded inside double quotes
                raise _Refused("backtick or backslash inside double quotes: put that text in single quotes (no ' inside)")
            quote = "" if ch == '"' else quote
        elif ch in "'\"":
            quote = ch
        elif ch in " \t;" or cmd.startswith("&&", i):
            if word:
                parts[-1].append((word, refs))
                word, refs = "", []
            if ch != " " and ch != "\t":
                parts.append([])
                i += 1 if ch == ";" else 2
                continue
            i += 1
            continue
        elif _SHELL_META.match(ch):
            raise _Refused(_META_FIX[ch])
        word += ch
        i += 1
    if quote:
        raise _Refused("a quote is not closed (a ' inside single quotes ends them): balance the quotes")
    if word:
        parts[-1].append((word, refs))
    if not parts[-1] and len(parts) > 1 and cmd.endswith(";"):
        parts.pop()  # a trailing `;`
    return parts


def refusal(command: str) -> str | None:
    """None for `mrgr …` command lines joined by `;` / `&&`, optionally with `name=literal`
    assignments between them whose names the mrgr lines then use as $name / ${name}. Quoted
    arguments are fine. Otherwise why the line is refused and how to write it: pipes,
    redirection, substitution, other commands and unassigned variables aren't allowed."""
    command = (command or "").strip()
    if not command:
        return "only mrgr shell commands are allowed"
    try:
        parts = _parts(command)
    except _Refused as e:
        return str(e)
    assigned: set[str] = set()
    mrgr = False
    for words in parts:
        if not words:
            return "empty command between ; or &&: remove the extra separator"
        if words[0][0] == COMMAND:
            unset = [r for _, refs in words for r in refs if r not in assigned]
            if unset:
                return (f"${unset[0]} is not set earlier on this line: set {unset[0]}=value before "
                        "the mrgr command, or write the value")
            mrgr = True
            continue
        for raw, refs in words:  # assignments only: none may prefix a command
            m = _ASSIGN.match(raw)
            if not m:
                return f"only mrgr commands are allowed: {raw[:40]} is not mrgr"
            if refs:
                return "an assigned value must be literal (no $ in it)"
            if not _OWN_NAME.fullmatch(m.group(1)):
                return "variable names: one letter or lower case, not *_proxy"
            assigned.add(m.group(1))
    return None if mrgr else "no mrgr command in the line"


def is_mrgr_command(command: str) -> bool:
    return refusal(command) is None


def _write_if_changed(path: str, text: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.mrgr-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def allow_claude(env: dict[str, str]) -> None:
    """Merge the mrgr rules into permissions.allow of Claude's user settings; nothing else changes."""
    config = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env["HOME"], ".claude")
    path = os.path.join(config, "settings.json")
    data: dict = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            logger.warning("Claude settings %s unreadable: mrgr not pre-allowed", path, exc_info=True)
            return
        if not isinstance(data, dict):
            logger.warning("Claude settings %s is not an object: mrgr not pre-allowed", path)
            return
    perms = data.setdefault("permissions", {})
    if not isinstance(perms, dict) or not isinstance(perms.setdefault("allow", []), list):
        logger.warning("Claude settings %s: unexpected permissions shape, mrgr not pre-allowed", path)
        return
    allow = perms["allow"]
    missing = [r for r in CLAUDE_RULES if r not in allow]
    if not missing:
        return
    allow.extend(missing)
    _write_if_changed(path, json.dumps(data, indent=2) + "\n")
    logger.info("Claude settings %s: pre-allowed %s", path, ", ".join(missing))


def allow_codex(env: dict[str, str]) -> None:
    config = env.get("CODEX_HOME") or os.path.join(env["HOME"], ".codex")
    path = os.path.join(config, "rules", CODEX_RULES_FILE)
    if _write_if_changed(path, CODEX_RULES):
        logger.info("Codex rules %s: pre-allowed mrgr", path)


# A talker session (team member, mrgr commands only) runs in the harness's ask-first permission
# mode, so its tool calls come to mrgr's ACP client, which refuses all but plain mrgr commands. The
# mode is a generic ACP session config option (category "mode"); its id is the one value per
# harness. Harnesses not listed keep their mode (the talker's jail and the refusals still hold).
ASK_FIRST_MODES = {"claude-acp": "default", "codex-acp": "read-only"}


def ask_first_mode(harness_id: str) -> str | None:
    return ASK_FIRST_MODES.get((harness_id or "").removeprefix("acp-"))


# Registry id -> how that harness is told. Harnesses not listed only ask the ACP client.
_BY_HARNESS = {"claude-acp": allow_claude, "codex-acp": allow_codex}


def allow_in_config(registry_id: str, env: dict[str, str]) -> None:
    """Pre-allow mrgr in the harness's own config (its home from env). Never fails a launch."""
    fn = _BY_HARNESS.get(registry_id)
    if fn is None or not env.get("HOME"):
        return
    try:
        fn(env)
    except OSError:
        logger.warning("Pre-allowing mrgr for %s failed", registry_id, exc_info=True)
