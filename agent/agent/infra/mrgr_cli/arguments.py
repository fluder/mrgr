"""Reads the command line by the usage text, for quick.py: the result is docopt's, in a few milliseconds.

Only the plain forms are known here. Anything else (a wrong command line, a shortened option, a new
form in the usage text) gives None, and the full client asks docopt."""
import re

_TOKEN = re.compile(r"\s*(\.\.\.|[\[\]()|]|--[\w-]+(?:=<[^>]+>)?|--|<[^>]+>|[a-z][\w-]*)")
_REPEATED = re.compile(r"(--[\w-]+(?==)|<[^>]+>)(?:=<[^>]+>)?\]?\.\.\.")
_OPTION = re.compile(r"\n *(?:-\w )?(--[\w-]+)(=?)(.*(?:\n(?! *[<-]).+)*)")
_DEFAULT = re.compile(r"\[default: (.*)\]", re.I)


def read(text: str, argv: list[str]) -> dict | None:
    """The arguments as docopt gives them (keys of the called group only), None when not sure."""
    if not argv or "-h" in argv or "--help" in argv:
        return None
    prepared = _prepare(text, argv[0])
    return _run(prepared, argv) if prepared else None


def _usage_lines(text):
    return text[text.index("Usage:") + 6:].split("\n\n", 1)[0].strip("\n").splitlines()


def _parse_line(line):
    """[(name, takes value, optional, repeated, choice)] of one usage line; None for a form not known here."""
    items, pos, start, optional, choice = [], 0, None, False, False
    line = line.strip()
    while pos < len(line):
        m = _TOKEN.match(line, pos)
        if not m:
            return None
        pos, tok = m.end(), m.group(1)
        if tok in ("[", "("):
            if start is not None:
                return None  # nested
            start, optional, choice = len(items), tok == "[", False
        elif tok in ("]", ")"):
            if start is None:
                return None
            if choice:
                items[start:] = [(n, v, o, r, start + 1) for n, v, o, r, _ in items[start:]]
            elif len(items) - start != 1:
                return None
            start, optional = None, False
        elif tok == "|":
            if start is None:
                return None
            choice = True
        elif tok == "...":
            if not items or items[-1][4]:
                return None
            items[-1] = (*items[-1][:3], True, 0)
        else:
            name, eq, _ = tok.partition("=")
            items.append((name, bool(eq), optional, False, 0))
    return items[1:] if start is None else None  # without the program name


def _split_argv(argv, takes):
    """(positionals, {option: [values]}), like docopt; None for anything but options written out in full."""
    words, given, i = [], {}, 0
    while i < len(argv):
        tok = argv[i]
        i += 1
        if tok == "--":
            words += argv[i - 1:]
            break
        if tok.startswith("--"):
            name, eq, value = tok.partition("=")
            if name not in takes or bool(eq) > takes[name]:
                return None
            if not eq and takes[name]:
                if i == len(argv):
                    return None
                value = argv[i]
                i += 1
            given.setdefault(name, []).append(value if takes[name] else True)
        elif tok.startswith("-") and tok != "-":
            return None
        else:
            words.append(tok)
    return words, given


def _match(items, words, given, repeated):
    got, left, at, chosen = {}, dict(given), 0, {}
    for name, value, optional, many, choice in items:
        if name.startswith("--") and name != "--":
            vals = left.pop(name, None)
            ok = vals is not None
            if ok and len(vals) > 1 and not many:
                return None
            if ok:
                got[name] = vals if name in repeated else vals[0]
        elif name.startswith("<"):
            ok = at < len(words) and not chosen.get(choice)
            if ok:
                vals = words[at:] if many else words[at:at + 1]
                at += len(vals)
                got[name] = vals if name in repeated else vals[0]
        else:
            ok = at < len(words) and words[at] == name
            if ok:
                at += 1
                got[name] = True
        if choice:
            chosen[choice] = chosen.get(choice, 0) + ok
            if chosen[choice] > 1:
                return None
        elif not ok and not optional:
            return None
    for name, _, optional, _, choice in items:
        if choice and not optional and not chosen[choice]:
            return None
    return got if at == len(words) and not left else None


def _prepare(text, group):
    lines = [_parse_line(x) for x in _usage_lines(text) if x.split()[1:2] == [group]]
    if not lines or None in lines:
        return None
    takes, empty = {}, {}
    repeated = set(_REPEATED.findall(text[:text.index("\n\n", text.index("Usage:"))]))
    for items in lines:
        for name, value, *_ in items:
            if name.startswith("--") and name != "--":
                if takes.setdefault(name, value) != value:
                    return None
            empty[name] = [] if name in repeated else None if value or name[0] == "<" else False
    seen = set()
    for name, eq, rest in _OPTION.findall(text):
        if name in takes:
            if name in seen or bool(eq) != takes[name]:
                return None  # described twice or in another way: docopt has its own mind there
            seen.add(name)
            default = _DEFAULT.search(rest) if eq else None
            if default:
                empty[name] = default.group(1).split() if name in repeated else default.group(1)
    return lines, takes, empty, repeated


def _run(prepared, argv):
    lines, takes, empty, repeated = prepared
    split = _split_argv(argv, takes)
    if split is None:
        return None
    for items in lines:
        got = _match(items, *split, repeated)
        if got is not None:
            return {**empty, **got}
    return None
