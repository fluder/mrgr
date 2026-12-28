"""Terminal output helpers shared by the command modules."""

import sys

from agent.shared.refusal import refusal_text

# The line printed once before anything mrgr appends to a command's own output (command reminders,
# the mid-turn preview of new items): the UI shows what follows the last such line as "mrgr added".
# The same line inside a command's own output (a message, a comment, a note...) is printed escaped.
ADDED_MARKER = "[mrgr added]"
_ESCAPED_MARKER = "\\" + ADDED_MARKER


class _MarkerEscaping:
    """A text stream wrapper that prints a line equal to ADDED_MARKER escaped (whole lines only:
    the marker is matched once its line is complete)."""

    def __init__(self, stream) -> None:
        self._stream = stream
        self._pending = ""
        self.ends_line = True  # the last character written was a newline (or nothing written yet)

    def write(self, text: str) -> int:
        self._pending += text
        if "\n" in self._pending:
            done, self._pending = self._pending.rsplit("\n", 1)
            self._emit(done + "\n")
        return len(text)

    def flush(self) -> None:
        if self._pending:
            pending, self._pending = self._pending, ""
            self._emit(pending)
        self._stream.flush()

    def raw_line(self, line: str) -> None:
        """Write `line` unescaped on its own line."""
        self.flush()
        self._stream.write(("" if self.ends_line else "\n") + line + "\n")
        self.ends_line = True

    def __getattr__(self, name):  # fileno, isatty, buffer, encoding...
        return getattr(self._stream, name)

    def _emit(self, text: str) -> None:
        lines = text.split("\n")
        text = "\n".join(_ESCAPED_MARKER + line[len(ADDED_MARKER):] if line.rstrip("\r") == ADDED_MARKER else line
                         for line in lines)
        self._stream.write(text)
        self.ends_line = text.endswith("\n")


def install_marker_escaping() -> None:
    """Escape the marker line in everything the command prints (stdout and stderr)."""
    if not isinstance(sys.stdout, _MarkerEscaping):
        sys.stdout = _MarkerEscaping(sys.stdout)
    if not isinstance(sys.stderr, _MarkerEscaping):
        sys.stderr = _MarkerEscaping(sys.stderr)


_marker_printed = False


def print_added(text: str) -> None:
    """Print what mrgr appends to a command's output: after the marker line (once per command)."""
    global _marker_printed
    sys.stderr.flush()
    print()  # a blank line before it, as always
    if not _marker_printed:
        _marker_printed = True
        if isinstance(sys.stdout, _MarkerEscaping):
            sys.stdout.raw_line(ADDED_MARKER)
        else:
            print(ADDED_MARKER)
    print(text)


def fail(message: str, code: int = 1):
    sys.stdout.flush()  # with 2>&1 into a file the error stays the last line
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def refuse_if(result) -> None:
    """A server refusal is a normal result: print its plain text and exit 1."""
    text = refusal_text(result)
    if text is not None:
        print(text)
        sys.exit(1)


def col(value: str, width: int) -> str:
    if len(value) > width:
        return value[: width - 1] + "…"
    return value.ljust(width)


def hr(char: str = "─", width: int = 72) -> str:
    return char * width


def target_params(args: dict) -> dict:
    """Build selector/x/y kwargs from parsed docopt args."""
    p: dict = {}
    if args.get("<selector>"):
        p["selector"] = args["<selector>"]
    if args.get("--x") is not None:
        p["x"] = float(args["--x"])
    if args.get("--y") is not None:
        p["y"] = float(args["--y"])
    return p
