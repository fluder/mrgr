"""
Minimal VT100/xterm terminal emulator for clean PTY snapshot extraction.
"""


from agent.log import claude as _logger


class TerminalBuffer:
    """Minimal VT100 terminal emulator for clean PTY snapshot extraction.

    Maintains a 2D character buffer (rows × cols) and processes raw PTY bytes
    including ANSI/VT100/xterm escape sequences.  After feeding data the caller
    can call ``snapshot_rows()`` / ``snapshot_bytes()`` to get the clean rendered
    screen — no spinner garbling, no cursor-positioning artifacts.

    Handled sequences
    -----------------
    Control chars  : CR, LF, BS, BEL, NUL (ignored)
    CSI sequences  : cursor position (H/f), cursor up/down/left/right (A-D),
                     cursor horizontal absolute (G), cursor vertical absolute (d),
                     erase in line (K), erase in display (J),
                     delete chars (P), insert chars (@), scroll up/down (S/T),
                     private mode set/reset (?h/?l — ignored), all SGR (m — ignored)
    OSC sequences  : consumed and ignored (hyperlinks, title, etc.)
    Fe sequences   : 2-byte ESC+char — ignored
    """

    def __init__(self, rows: int = 65, cols: int = 220, log_path: str | None = None) -> None:
        self.rows = rows
        self.cols = cols
        self._buf: list[list[str]] = [[" "] * cols for _ in range(rows)]
        self._row = 0
        self._col = 0
        self._carry: bytes = b""
        self._scroll_top: int = 0
        self._scroll_bot: int = rows - 1
        self._pending_wrap: bool = False
        self.raw: bytearray = bytearray()
        self.log_path: str | None = log_path

    def reset(self) -> None:
        self._buf = [[" "] * self.cols for _ in range(self.rows)]
        self._row = 0
        self._col = 0
        self._carry = b""
        self._scroll_top = 0
        self._scroll_bot = self.rows - 1
        self._pending_wrap = False
        self.raw = bytearray()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def feed(self, data: bytes) -> None:
        """Process raw PTY bytes and update the virtual screen."""
        _logger.debug("terminal_buffer: feed %d bytes", len(data))
        self.raw.extend(data)
        if self.log_path:
            try:
                with open(self.log_path, "ab") as f:
                    f.write(data)
            except OSError as exc:
                _logger.warning("terminal_buffer: log write failed: %s", exc)
        data = self._carry + data
        self._carry = b""
        i = 0
        n = len(data)

        while i < n:
            b = data[i]

            if b == 0x1b:  # ESC
                if i + 1 >= n:
                    self._carry = data[i:]
                    break
                nxt = data[i + 1]

                if nxt == ord('['):
                    # CSI sequence: ESC [ [params] final
                    j = i + 2
                    while j < n and chr(data[j]) in '0123456789;?<=>':
                        j += 1
                    if j >= n:
                        self._carry = data[i:]
                        break
                    params_str = data[i + 2:j].decode('ascii', errors='replace')
                    final_char = chr(data[j])
                    self._handle_csi(params_str, final_char)
                    i = j + 1

                elif nxt == ord(']'):
                    # OSC sequence: ESC ] ... BEL or ST
                    j = i + 2
                    while j < n:
                        if data[j] == 0x07:          # BEL terminator
                            j += 1
                            break
                        if data[j] == 0x1b and j + 1 < n and data[j + 1] == ord('\\'):
                            j += 2                   # ST terminator
                            break
                        j += 1
                    else:
                        self._carry = data[i:]
                        break
                    i = j  # OSC content ignored

                else:
                    # Fe or other 2-byte sequence — ignore
                    i += 2

            elif b == 0x0d:  # CR — go to column 0
                self._col = 0
                self._pending_wrap = False
                i += 1

            elif b == 0x0a:  # LF — next row (scroll if at bottom of scroll region)
                self._pending_wrap = False
                if self._row == self._scroll_bot:
                    top, bot = self._scroll_top, self._scroll_bot
                    region = self._buf[top:bot + 1]
                    region = region[1:] + [[' '] * self.cols]
                    self._buf[top:bot + 1] = region
                else:
                    self._row = min(self._row + 1, self.rows - 1)
                i += 1

            elif b == 0x08:  # BS — move left
                self._pending_wrap = False
                self._col = max(0, self._col - 1)
                i += 1

            elif b < 0x20 or b == 0x7f:  # Other C0/DEL — ignore
                i += 1

            else:
                # Printable character (including multi-byte UTF-8)
                if b < 0x80:
                    ch = chr(b)
                    width = 1
                elif b < 0xc0:
                    i += 1     # stray continuation byte — skip
                    continue
                elif b < 0xe0:
                    width = 2
                    if i + width > n:
                        self._carry = data[i:]
                        break
                    try:
                        ch = data[i:i + width].decode('utf-8')
                    except UnicodeDecodeError:
                        ch = '\ufffd'
                elif b < 0xf0:
                    width = 3
                    if i + width > n:
                        self._carry = data[i:]
                        break
                    try:
                        ch = data[i:i + width].decode('utf-8')
                    except UnicodeDecodeError:
                        ch = '\ufffd'
                else:
                    width = 4
                    if i + width > n:
                        self._carry = data[i:]
                        break
                    try:
                        ch = data[i:i + width].decode('utf-8')
                    except UnicodeDecodeError:
                        ch = '\ufffd'

                # Lazy/pending wrap: if the last char filled the line, defer
                # the wrap until the next printable char arrives (xterm standard).
                if self._pending_wrap:
                    self._pending_wrap = False
                    if self._row == self._scroll_bot:
                        top, bot = self._scroll_top, self._scroll_bot
                        region = self._buf[top:bot + 1]
                        region = region[1:] + [[' '] * self.cols]
                        self._buf[top:bot + 1] = region
                    else:
                        self._row = min(self._row + 1, self.rows - 1)
                    self._col = 0

                if self._col < self.cols:
                    self._buf[self._row][self._col] = ch
                    self._col += 1
                    if self._col >= self.cols:
                        # Reached end of line — set pending wrap instead of
                        # wrapping immediately (xterm lazy-wrap behaviour).
                        self._col = self.cols - 1
                        self._pending_wrap = True

                i += width

    def snapshot_rows(self) -> list[str]:
        """Return clean rendered rows (trailing spaces stripped)."""
        return [''.join(row).rstrip() for row in self._buf]

    def snapshot_bytes(self) -> bytes:
        """Return rendered screen as UTF-8 bytes with rows joined by \\n."""
        return '\n'.join(self.snapshot_rows()).encode('utf-8', errors='replace')

    # ------------------------------------------------------------------
    # CSI dispatch
    # ------------------------------------------------------------------

    def _handle_csi(self, params: str, final: str) -> None:
        # Any explicit CSI sequence cancels a pending wrap.
        self._pending_wrap = False

        def _p(idx: int, default: int) -> int:
            parts = params.split(';')
            if idx < len(parts) and parts[idx].strip():
                try:
                    return int(parts[idx])
                except ValueError:
                    pass
            return default

        if final in ('H', 'f'):
            # Cursor position: row;col (1-based)
            r = max(0, min(_p(0, 1) - 1, self.rows - 1))
            c = max(0, min(_p(1, 1) - 1, self.cols - 1))
            self._row, self._col = r, c

        elif final == 'A':
            self._row = max(0, self._row - _p(0, 1))

        elif final == 'B':
            self._row = min(self.rows - 1, self._row + _p(0, 1))

        elif final == 'C':
            self._col = min(self.cols - 1, self._col + _p(0, 1))

        elif final == 'D':
            self._col = max(0, self._col - _p(0, 1))

        elif final == 'G':
            # Cursor horizontal absolute (1-based)
            self._col = max(0, min(_p(0, 1) - 1, self.cols - 1))

        elif final == 'd':
            # Cursor vertical absolute (1-based)
            self._row = max(0, min(_p(0, 1) - 1, self.rows - 1))

        elif final == 'K':
            # Erase in line
            n = _p(0, 0)
            if n == 0:
                for c in range(self._col, self.cols):
                    self._buf[self._row][c] = ' '
            elif n == 1:
                for c in range(0, self._col + 1):
                    self._buf[self._row][c] = ' '
            elif n == 2:
                self._buf[self._row] = [' '] * self.cols

        elif final == 'J':
            # Erase in display
            n = _p(0, 0)
            if n == 0:
                for c in range(self._col, self.cols):
                    self._buf[self._row][c] = ' '
                for r in range(self._row + 1, self.rows):
                    self._buf[r] = [' '] * self.cols
            elif n == 1:
                for r in range(0, self._row):
                    self._buf[r] = [' '] * self.cols
                for c in range(0, self._col + 1):
                    self._buf[self._row][c] = ' '
            elif n in (2, 3):
                self._buf = [[' '] * self.cols for _ in range(self.rows)]
                self._row = 0
                self._col = 0

        elif final == 'P':
            # Delete N characters
            n = max(1, _p(0, 1))
            row = self._buf[self._row]
            del row[self._col:self._col + n]
            row.extend([' '] * n)

        elif final == '@':
            # Insert N blank characters
            n = max(1, _p(0, 1))
            row = self._buf[self._row]
            row[self._col:self._col] = [' '] * n
            del row[self.cols:]

        elif final == 'S':
            # Scroll up within scroll region
            n = max(1, _p(0, 1))
            top, bot = self._scroll_top, self._scroll_bot
            region = self._buf[top:bot + 1]
            region = region[n:] + [[' '] * self.cols for _ in range(n)]
            self._buf[top:bot + 1] = region

        elif final == 'T':
            # Scroll down within scroll region
            n = max(1, _p(0, 1))
            top, bot = self._scroll_top, self._scroll_bot
            region = self._buf[top:bot + 1]
            region = [[' '] * self.cols for _ in range(n)] + region[:-n]
            self._buf[top:bot + 1] = region

        elif final == 'r':
            # DECSTBM — set scroll region (1-based, 0 params = full screen)
            top = _p(0, 1) - 1
            bot = _p(1, self.rows) - 1
            self._scroll_top = max(0, min(top, self.rows - 1))
            self._scroll_bot = max(0, min(bot, self.rows - 1))
            # Cursor goes to home on scroll-region change
            self._row = 0
            self._col = 0

        elif final in ('h', 'l'):
            # Private mode set/reset — handle alternate screen switches
            if '1049' in params or ('?' in params and '47' in params):
                # Enter/leave alternate screen: treat as full clear
                self._buf = [[' '] * self.cols for _ in range(self.rows)]
                self._row = 0
                self._col = 0
                self._scroll_top = 0
                self._scroll_bot = self.rows - 1

        # SGR (m) and other unhandled sequences — ignore
