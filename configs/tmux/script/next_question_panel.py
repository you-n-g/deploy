#!/usr/bin/env -S python3 -S
"""Fast, zero-dependency touch popup for TMA candidate next questions and saved sentences."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import select
import shlex
import signal
import subprocess
import sys
import termios
import time
import tty
import unicodedata


SCRIPT_DIR = Path(__file__).resolve().parent
GENERATE_SCRIPT = SCRIPT_DIR / "generate_tma_next_question.py"

SNAPSHOT_FMT = (
    "#{window_id}\t"
    "#{session_name}:#{window_index}.#{pane_index} #{window_name}\t"
    "#{@tma_next_question_enabled}\t"
    "#{@ai_agent_running}\t"
    "#{@tma_next_question_status}\t"
    "#{@tma_next_question_turn}\t"
    "#{@tma_next_question}"
)

SGR_MOUSE_RE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")

# ANSI 256-color palette (Gruvbox / dark-friendly high contrast)
RST = "\033[0m"
HDR_STYLE = "\033[48;5;236;38;5;250;1m"
DIV_STYLE = "\033[48;5;235;38;5;109;1m"
EMPTY_STYLE = "\033[48;5;235;38;5;245m"
CAND_EVEN = "\033[48;5;237;38;5;150m"
CAND_ODD = "\033[48;5;235;38;5;150m"
SENT_EVEN = "\033[48;5;237;38;5;252m"
SENT_ODD = "\033[48;5;235;38;5;252m"
PILL_EVEN = "\033[48;5;24;38;5;231;1m"
PILL_ODD = "\033[48;5;23;38;5;231;1m"
REGEN_STYLE = "\033[48;5;25;38;5;231;1m"
CLOSE_STYLE = "\033[48;5;239;38;5;252;1m"


class PanelError(RuntimeError):
    pass


def tmux(*args: str, socket: str | None = None) -> str:
    cmd = ["tmux", *(["-S", socket] if socket else []), *args]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise PanelError(res.stderr.strip() or f"tmux {args[0]} failed ({res.returncode})")
    return res.stdout.rstrip("\n")


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def str_width(text: str) -> int:
    return sum(char_width(c) for c in text)


def pad_or_trim(text: str, width: int) -> str:
    if width <= 0:
        return ""
    out: list[str] = []
    used = 0
    for ch in text:
        w = char_width(ch)
        if used + w > width:
            break
        out.append(ch)
        used += w
    if used < width:
        out.append(" " * (width - used))
    return "".join(out)


def center_cell(text: str, width: int) -> str:
    w = str_width(text)
    if w >= width:
        return pad_or_trim(text, width)
    left = (width - w) // 2
    right = width - w - left
    return (" " * left) + text + (" " * right)


def wrap_padded(text: str, inner_width: int) -> list[str]:
    if inner_width <= 2:
        return [pad_or_trim(text, max(1, inner_width))]
    lines: list[str] = []
    cur: list[str] = []
    used = 0
    clean = " ".join(text.split())
    for ch in clean:
        w = char_width(ch)
        if used + w > inner_width and cur:
            lines.append("".join(cur) + (" " * (inner_width - used)))
            cur = [ch]
            used = w
        else:
            cur.append(ch)
            used += w
    if cur or not lines:
        lines.append("".join(cur) + (" " * (inner_width - used)))
    return lines


@dataclass(frozen=True)
class PaneSnapshot:
    window_id: str
    title: str
    enabled: str
    running: str
    status: str
    turn: str
    questions: tuple[str, ...]
    message: str


def parse_snapshot(raw: str, pane: str) -> PaneSnapshot:
    parts = raw.split("\t", 6)
    if len(parts) != 7:
        raise PanelError(f"unexpected tmux snapshot for {pane}: {raw!r}")
    window_id, title, enabled, running, status, turn, payload_raw = parts
    questions: tuple[str, ...] = ()
    message = ""
    if payload_raw.strip():
        payload = json.loads(payload_raw)
        if isinstance(payload.get("questions"), list):
            questions = tuple(str(q) for q in payload["questions"] if str(q).strip())
        if isinstance(payload.get("message"), str):
            message = payload["message"]
        if not status and isinstance(payload.get("state"), str):
            status = payload["state"]
    return PaneSnapshot(
        window_id=window_id,
        title=title,
        enabled=enabled,
        running=running,
        status=status,
        turn=turn,
        questions=questions,
        message=message,
    )


def read_snapshot(pane: str, socket: str | None = None) -> PaneSnapshot:
    return parse_snapshot(tmux("display-message", "-p", "-t", pane, SNAPSHOT_FMT, socket=socket), pane)


def resolve_sentences_path() -> Path:
    override = os.environ.get("TMA_FAST_SENTENCES", "")
    if override:
        return Path(override)
    farside = Path.home() / "farside"
    if (farside / ".git").exists():
        return farside / "vim-fast-sentences"
    xdg = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
    return xdg / "tma/vim-fast-sentences"


def load_saved_sentences() -> list[tuple[int, str]]:
    path = resolve_sentences_path()
    if not path.is_file():
        return []
    items: list[tuple[int, str]] = []
    for line in path.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        if len(line) >= 2 and line[0].isdigit() and line[1] == " ":
            text = line[2:].strip()
            if text:
                items.append((int(line[0]), text))
    return items


class FastPanel:
    PILL_WIDTH = 4  # " 填 " = 1 + 2 + 1 = 4 columns

    def __init__(self, target_pane: str, socket: str | None = None,
                 client: str | None = None, sentences: list[tuple[int, str]] | None = None) -> None:
        self.target_pane = target_pane
        self.socket = socket
        self.client = client
        self.self_pane = os.environ.get("TMUX_PANE", "")
        self.sentences = load_saved_sentences() if sentences is None else sentences
        self.snapshot: PaneSnapshot | None = None
        self.scroll = 0
        self.max_scroll = 0
        # Per visible body row (0-indexed from row 2): None or prompt_text string
        self.visible_prompts: list[str | None] = []
        self.cols = 80
        self.rows = 24
        self.sess_id = ""
        self.win_id = ""
        self.running_loop = True

    def query_state(self) -> tuple[PaneSnapshot, bool]:
        """Fetch target snapshot, self active state, and any stray preview panes in ONE tmux call."""
        if self.self_pane:
            out = tmux(
                "display-message", "-p", "-t", self.target_pane, SNAPSHOT_FMT, ";",
                "display-message", "-p", "-t", self.self_pane,
                "#{session_id} #{window_id} #{pane_active} #{window_active}", ";",
                "list-panes", "-t", self.self_pane, "-f", "#{@tma_next_question_preview}", "-F", "#{pane_id}",
                socket=self.socket,
            )
            lines = out.splitlines()
            snap = parse_snapshot(lines[0], self.target_pane)
            sess_id, win_id, p_act, w_act = lines[1].split()
            self.sess_id, self.win_id = sess_id, win_id
            for prev_id in lines[2:]:
                if prev_id:
                    subprocess.run(
                        ["tmux", *(["-S", self.socket] if self.socket else []), "kill-pane", "-t", prev_id],
                        stderr=subprocess.DEVNULL,
                    )
            return snap, (p_act == "1" and w_act == "1")
        snap = read_snapshot(self.target_pane, socket=self.socket)
        return snap, True

    def install_hooks(self) -> None:
        if not (self.self_pane and self.sess_id and self.win_id):
            return
        # Always use global (-g / -gw) indexed hooks on a dedicated slot (97,
        # avoiding float_position's 95 and english-correction's 96): scoped
        # session/window hooks shadow all global hooks of the same name and
        # leave an empty shadowing array behind after `-u hook[idx]`.
        unhook = (
            "set-hook -gwu window-pane-changed[97] ; "
            "set-hook -gu session-window-changed[97] ; "
            "set-hook -gu client-session-changed[97]"
        )
        close_cmd = f"{unhook} ; kill-pane -t {self.self_pane}"
        cmds: list[str] = [
            "set-option", "-pq", "-t", self.self_pane, "@tma_next_question_picker", self.target_pane,
            ";", "set-hook", "-gw", "window-pane-changed[97]",
            f'if-shell -F "#{{&&:#{{==:#{{window_id}},{self.win_id}}},#{{!=:#{{pane_id}},{self.self_pane}}}}}" "{close_cmd}"',
            ";", "set-hook", "-g", "session-window-changed[97]",
            f'if-shell -F "#{{&&:#{{==:#{{session_id}},{self.sess_id}}},#{{!=:#{{window_id}},{self.win_id}}}}}" "{close_cmd}"',
        ]
        if self.client:
            cmds.extend([
                ";", "set-hook", "-g", "client-session-changed[97]",
                f'if-shell -F "#{{&&:#{{==:#{{client_name}},{self.client}}},#{{!=:#{{session_id}},{self.sess_id}}}}}" "{close_cmd}"',
            ])
        cmds.extend([
            ";", "if-shell", "-t", self.self_pane, "-F", "#{!:#{&&:#{pane_active},#{window_active}}}", close_cmd,
        ])
        tmux(*cmds, socket=self.socket)

    def clear_hooks(self) -> None:
        if not (self.sess_id and self.win_id):
            return
        subprocess.run(
            [
                "tmux", *(["-S", self.socket] if self.socket else []),
                "set-hook", "-gwu", "window-pane-changed[97]",
                ";", "set-hook", "-gu", "session-window-changed[97]",
                ";", "set-hook", "-gu", "client-session-changed[97]",
            ],
            stderr=subprocess.DEVNULL,
        )

    def build_rows(self, cols: int) -> list[tuple[str, str | None]]:
        snap = self.snapshot
        assert snap is not None
        rows: list[tuple[str, str | None]] = []
        text_cols = max(8, cols - self.PILL_WIDTH)
        inner_cols = max(4, text_cols - 2)

        def append_item(badge: str, prompt: str, idx: int, is_candidate: bool) -> None:
            card_style = (CAND_EVEN if idx % 2 == 0 else CAND_ODD) if is_candidate else (SENT_EVEN if idx % 2 == 0 else SENT_ODD)
            pill_style = PILL_EVEN if idx % 2 == 0 else PILL_ODD
            wrapped = wrap_padded(f"{badge} {prompt}", inner_cols)
            mid = len(wrapped) // 2
            for line_i, seg in enumerate(wrapped):
                pill_txt = " 填 " if line_i == mid else "    "
                rendered = f"{card_style} {seg} {pill_style}{pill_txt}{RST}"
                rows.append((rendered, prompt))

        if snap.running == "1":
            rows.append((f"{EMPTY_STYLE}{pad_or_trim(' 当前窗口正在运行回合…', cols)}{RST}", None))
        elif snap.status == "working":
            rows.append((f"{EMPTY_STYLE}{pad_or_trim(' 正在猜下一问，完成后自动刷出…', cols)}{RST}", None))
        elif snap.questions:
            for i, q in enumerate(snap.questions):
                append_item(f"{i + 1}.", q, i, True)
        elif snap.status == "unavailable":
            rows.append((f"{EMPTY_STYLE}{pad_or_trim(' 当前后端未接入候选预测', cols)}{RST}", None))
        elif snap.status == "error":
            detail = f": {snap.message}" if snap.message else ""
            rows.append((f"{EMPTY_STYLE}{pad_or_trim(f' 生成失败{detail}（点 ↻重猜 重试）', cols)}{RST}", None))
        else:
            rows.append((f"{EMPTY_STYLE}{pad_or_trim(' 暂无推荐问题（点 ↻重猜 生成）', cols)}{RST}", None))

        if self.sentences:
            rows.append((f"{DIV_STYLE}{pad_or_trim(' ── 常用句 ──', cols)}{RST}", None))
            for i, (slot, text) in enumerate(self.sentences):
                append_item(f"s{slot}", text, i, False)

        return rows

    def render(self, size: tuple[int, int] | None = None) -> list[str]:
        if size is None:
            try:
                sz = os.get_terminal_size()
                self.cols, self.rows = max(20, sz.columns), max(4, sz.lines)
            except OSError:
                pass
        else:
            self.cols, self.rows = size

        cols, rows = self.cols, self.rows
        snap = self.snapshot
        assert snap is not None
        body_h = max(1, rows - 2)
        all_rows = self.build_rows(cols)
        self.max_scroll = max(0, len(all_rows) - body_h)
        if self.scroll > self.max_scroll:
            self.scroll = self.max_scroll

        state_icon = "●" if snap.running == "1" else "○"
        scroll_hint = f" [{self.scroll + 1}-{min(len(all_rows), self.scroll + body_h)}/{len(all_rows)}]" if self.max_scroll > 0 else ""
        hdr_text = f" {state_icon} {snap.title} · 点句直发 / [填]仅粘贴{scroll_hint}"
        header = f"{HDR_STYLE}{pad_or_trim(hdr_text, cols)}{RST}"

        visible = all_rows[self.scroll : self.scroll + body_h]
        self.visible_prompts = [p for _, p in visible]
        body_out = [line for line, _ in visible]
        blank = f"{EMPTY_STYLE}{' ' * cols}{RST}"
        while len(body_out) < body_h:
            body_out.append(blank)
            self.visible_prompts.append(None)

        left_w = cols // 2
        right_w = cols - left_w
        footer = f"{REGEN_STYLE}{center_cell('↻ 重猜', left_w)}{CLOSE_STYLE}{center_cell('✕ 关闭', right_w)}{RST}"

        return [header, *body_out, footer]

    def draw(self) -> None:
        frame = "\033[H" + "\r\n".join(self.render())
        sys.stdout.write(frame)
        sys.stdout.flush()

    def deliver_prompt(self, text: str, *, send: bool) -> None:
        buf_name = f"tma-nq-{os.getpid()}"
        tmux("set-buffer", "-b", buf_name, "--", text, socket=self.socket)
        try:
            tmux("paste-buffer", "-p", "-b", buf_name, "-t", self.target_pane, socket=self.socket)
        finally:
            subprocess.run(
                ["tmux", *(["-S", self.socket] if self.socket else []), "delete-buffer", "-b", buf_name],
                stderr=subprocess.DEVNULL,
            )
        if send:
            q_pane = shlex.quote(self.target_pane)
            q_sock = f"-S {shlex.quote(self.socket)} " if self.socket else ""
            tmux("run-shell", "-b", f"sleep 2; tmux {q_sock}send-keys -t {q_pane} Enter", socket=self.socket)
        self.running_loop = False

    def trigger_regenerate(self) -> None:
        snap = read_snapshot(self.target_pane, socket=self.socket)
        if snap.running == "1":
            return
        turn = f"manual-{os.getpid()}-{int(time.time() * 1000)}"
        worker = shlex.join([sys.executable, str(GENERATE_SCRIPT), self.target_pane, turn])
        tmux(
            "set-option", "-pq", "-t", self.target_pane, "@tma_next_question_turn", turn, ";",
            "set-option", "-pq", "-t", self.target_pane, "@tma_next_question_status", "working", ";",
            "set-option", "-pq", "-t", self.target_pane, "@tma_next_question", '{"state":"working"}', ";",
            "run-shell", "-b", worker,
            socket=self.socket,
        )
        self.snapshot, _ = self.query_state()
        self.draw()

    def handle_tap(self, x: int, y: int) -> None:
        """Handle 1-indexed terminal tap coordinates (x, y)."""
        if y == self.rows:
            if x <= self.cols // 2:
                self.trigger_regenerate()
            else:
                self.running_loop = False
            return
        if 2 <= y <= self.rows - 1:
            row_idx = y - 2
            if 0 <= row_idx < len(self.visible_prompts):
                prompt = self.visible_prompts[row_idx]
                if prompt is not None:
                    send = x <= (self.cols - self.PILL_WIDTH)
                    self.deliver_prompt(prompt, send=send)

    def handle_input(self, data: bytes, press_pos: list[int | None]) -> None:
        pos = 0
        while pos < len(data) and self.running_loop:
            m = SGR_MOUSE_RE.match(data, pos)
            if m:
                btn, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                kind = m.group(4)
                pos = m.end()
                if btn == 64 and kind == b"M":
                    if self.scroll > 0:
                        self.scroll = max(0, self.scroll - 2)
                        self.draw()
                elif btn == 65 and kind == b"M":
                    if self.scroll < self.max_scroll:
                        self.scroll = min(self.max_scroll, self.scroll + 2)
                        self.draw()
                elif btn == 0 and kind == b"M":
                    press_pos[0], press_pos[1] = x, y
                elif btn == 0 and kind == b"m":
                    px, py = press_pos
                    press_pos[0] = press_pos[1] = None
                    if py is None or abs(y - py) <= 1:
                        self.handle_tap(x, y)
                continue

            # CSI sequences (arrows, CSI-u Escape \x1b[27u / \x1b[27;1u)
            if data[pos : pos + 2] == b"\x1b[":
                end = pos + 2
                while end < len(data) and not (0x40 <= data[end] <= 0x7E):
                    end += 1
                seq = data[pos : end + 1]
                pos = end + 1
                if seq in (b"\x1b[27u", b"\x1b[27;1u"):
                    self.running_loop = False
                elif seq == b"\x1b[A" and self.scroll > 0:
                    self.scroll -= 1
                    self.draw()
                elif seq == b"\x1b[B" and self.scroll < self.max_scroll:
                    self.scroll += 1
                    self.draw()
                continue

            ch = data[pos : pos + 1]
            pos += 1
            if ch in (b"\x1b", b"q"):
                self.running_loop = False
            elif ch in (b"1", b"2", b"3"):
                idx = int(ch) - 1
                if self.snapshot and idx < len(self.snapshot.questions):
                    self.deliver_prompt(self.snapshot.questions[idx], send=True)
            elif ch in (b"!", b"@", b"#"):
                idx = {b"!": 0, b"@": 1, b"#": 2}[ch]
                if self.snapshot and idx < len(self.snapshot.questions):
                    self.deliver_prompt(self.snapshot.questions[idx], send=False)
            elif ch == b"r":
                self.trigger_regenerate()
            elif ch == b"j" and self.scroll < self.max_scroll:
                self.scroll += 1
                self.draw()
            elif ch == b"k" and self.scroll > 0:
                self.scroll -= 1
                self.draw()

    def run(self) -> None:
        snap, active = self.query_state()
        if not active:
            return
        self.snapshot = snap

        fd = sys.stdin.fileno()
        old_tty = termios.tcgetattr(fd)
        resized = [False]

        def on_winch(_sig: int, _frm: object) -> None:
            resized[0] = True

        signal.signal(signal.SIGWINCH, on_winch)
        try:
            tty.setraw(fd)
            # Enter alt-screen, hide cursor, enable SGR mouse reporting, and draw FIRST frame immediately!
            sys.stdout.write("\033[?1049h\033[?25l\033[?1000h\033[?1006h")
            self.draw()
            self.install_hooks()

            press_pos: list[int | None] = [None, None]
            next_poll = time.monotonic() + 0.25
            while self.running_loop:
                timeout = max(0.0, next_poll - time.monotonic())
                ready, _, _ = select.select([fd], [], [], min(0.25, timeout))
                if resized[0]:
                    resized[0] = False
                    self.draw()
                if ready:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    self.handle_input(chunk, press_pos)
                    if not self.running_loop:
                        break
                if time.monotonic() >= next_poll:
                    next_poll = time.monotonic() + 0.25
                    try:
                        new_snap, active = self.query_state()
                    except PanelError:
                        break
                    if not active:
                        break
                    if new_snap != self.snapshot:
                        self.snapshot = new_snap
                        self.draw()
        finally:
            sys.stdout.write("\033[?1006l\033[?1000l\033[?25h\033[?1049l")
            sys.stdout.flush()
            termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)
            self.clear_hooks()


def main() -> int:
    args = sys.argv[1:]
    socket: str | None = None
    client: str | None = None
    while len(args) >= 2 and args[0] in ("--socket", "--client"):
        if args[0] == "--socket":
            socket = args[1]
        else:
            client = args[1]
        args = args[2:]
    if len(args) != 1:
        print("usage: next_question_panel.py [--socket SOCKET] [--client CLIENT] TARGET_PANE", file=sys.stderr)
        return 2
    target_pane = tmux("display-message", "-p", "-t", args[0], "#{pane_id}", socket=socket)
    FastPanel(target_pane, socket=socket, client=client).run()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PanelError as err:
        print(f"next_question_panel: {err}", file=sys.stderr)
        raise SystemExit(1) from err
