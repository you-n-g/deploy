#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "textual>=8.2,<9",
# ]
# ///
"""Compact touch-friendly popup for TMA candidate next questions, saved sentences, and quick actions."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Static


SCRIPT_DIR = Path(__file__).resolve().parent
GENERATE_SCRIPT = SCRIPT_DIR / "generate_tma_next_question.py"
VIM_FAST = SCRIPT_DIR.parents[2] / "helper_scripts/bin/vim-fast"

SNAPSHOT_FMT = (
    "#{window_id}\t"
    "#{session_name}:#{window_index}.#{pane_index} #{window_name}\t"
    "#{@tma_next_question_enabled}\t"
    "#{@ai_agent_running}\t"
    "#{@tma_next_question_status}\t"
    "#{@tma_next_question_turn}\t"
    "#{@tma_next_question}"
)


class PanelError(RuntimeError):
    pass


def tmux(*args: str, socket: str | None = None) -> str:
    cmd = ["tmux", *(["-S", socket] if socket else []), *args]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise PanelError(res.stderr.strip() or f"tmux {args[0]} failed ({res.returncode})")
    return res.stdout.rstrip("\n")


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


def read_snapshot(pane: str, socket: str | None = None) -> PaneSnapshot:
    raw = tmux("display-message", "-p", "-t", pane, SNAPSHOT_FMT, socket=socket)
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


def load_saved_sentences() -> list[tuple[int, str]]:
    if not VIM_FAST.exists():
        return []
    res = subprocess.run([str(VIM_FAST), "--resolve-sentences"], capture_output=True, text=True, check=True)
    path = Path(res.stdout.strip())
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


class SendCard(Static):
    """Compact multi-line tappable item that pastes and submits a prompt."""

    def __init__(self, badge: str, text: str, **kwargs) -> None:
        super().__init__(f"{badge} {text}", markup=False, **kwargs)
        self.prompt_text = text

    def on_click(self) -> None:
        app = self.app
        assert isinstance(app, NextQuestionApp)
        app.deliver_prompt(self.prompt_text, send=True)


class InsertPill(Static):
    """Compact side button that pastes into the composer without pressing Enter."""

    def __init__(self, text: str, **kwargs) -> None:
        super().__init__("填", markup=False, **kwargs)
        self.prompt_text = text

    def on_click(self) -> None:
        app = self.app
        assert isinstance(app, NextQuestionApp)
        app.deliver_prompt(self.prompt_text, send=False)


class ActionPill(Static):
    """Single-row touch button for the docked bottom control bar."""

    def __init__(self, label: str, action_name: str, **kwargs) -> None:
        super().__init__(label, markup=False, **kwargs)
        self.action_name = action_name

    def on_click(self) -> None:
        getattr(self.app, f"action_{self.action_name}")()


class NextQuestionApp(App[None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("1", "pick_candidate(1, True)", show=False),
        Binding("2", "pick_candidate(2, True)", show=False),
        Binding("3", "pick_candidate(3, True)", show=False),
        Binding("exclamation_mark", "pick_candidate(1, False)", show=False),
        Binding("at", "pick_candidate(2, False)", show=False),
        Binding("number_sign", "pick_candidate(3, False)", show=False),
        Binding("r", "regenerate", show=False),
        Binding("q,escape", "quit", show=False),
    ]
    CSS = """
    Screen { background: $surface; }
    #header-bar {
        dock: top;
        height: 1;
        padding: 0 1;
        background: $boost;
        color: $text-muted;
    }
    #body {
        height: 1fr;
        padding: 0;
        scrollbar-size-vertical: 1;
    }
    .section-divider {
        height: 1;
        padding: 0 1;
        color: $accent;
        text-style: bold;
    }
    .empty-state {
        padding: 0 1;
        color: $text-muted;
    }
    .prompt-row {
        height: auto;
        margin: 0;
    }
    .row-even .send-card { background: $panel; }
    .row-odd .send-card { background: $surface-lighten-1; }
    .send-card {
        width: 1fr;
        height: auto;
        padding: 0 1;
        color: $text;
    }
    .cand-card {
        color: $success-lighten-2;
    }
    .send-card:hover {
        background: $accent-darken-2;
        color: $text;
    }
    .insert-pill {
        width: 3;
        height: 100%;
        min-height: 1;
        background: $panel-darken-2;
        color: $accent;
        content-align: center middle;
        text-style: bold;
    }
    .row-odd .insert-pill {
        background: $panel-darken-1;
    }
    .insert-pill:hover {
        background: $accent;
        color: $surface;
    }
    #controls {
        dock: bottom;
        height: 1;
        background: $boost;
    }
    .ctrl-pill {
        width: 1fr;
        height: 1;
        content-align: center middle;
        text-style: bold;
    }
    #regen { background: $primary-darken-2; color: $text; }
    #close { background: $panel-darken-1; color: $text-muted; }
    .ctrl-pill:hover { background: $accent; color: $surface; }
    """

    def __init__(self, target_pane: str, socket: str | None = None,
                 sentences: list[tuple[int, str]] | None = None) -> None:
        super().__init__()
        self.target_pane = target_pane
        self.socket = socket
        self.sentences = load_saved_sentences() if sentences is None else sentences
        self.snapshot: PaneSnapshot | None = None

    def compose(self) -> ComposeResult:
        yield Static(id="header-bar", markup=False)
        with VerticalScroll(id="body"):
            yield Vertical(id="candidates-box")
            if self.sentences:
                yield Static("── 常用句 ──", classes="section-divider", markup=False)
                with Vertical(id="sentences-box"):
                    for idx, (slot, text) in enumerate(self.sentences):
                        parity = "row-even" if idx % 2 == 0 else "row-odd"
                        with Horizontal(classes=f"prompt-row {parity}"):
                            yield SendCard(f"s{slot}", text, classes="send-card", id=f"sent-send-{slot}")
                            yield InsertPill(text, classes="insert-pill", id=f"sent-ins-{slot}")
        with Horizontal(id="controls"):
            yield ActionPill("↻ 重猜", "regenerate", id="regen", classes="ctrl-pill")
            yield ActionPill("✕ 关闭", "close_panel", id="close", classes="ctrl-pill")

    def on_mount(self) -> None:
        self.self_pane = os.environ.get("TMUX_PANE", "")
        if self.self_pane:
            tmux("set-option", "-pq", "-t", self.self_pane, "@tma_next_question_picker", self.target_pane,
                 socket=self.socket)
        self.poll_snapshot()
        self.set_interval(0.25, self.poll_snapshot)

    def dismiss_passive_previews(self, window_id: str) -> None:
        rows = tmux("list-panes", "-t", window_id, "-F", "#{pane_id}\t#{@tma_next_question_preview}",
                    socket=self.socket)
        for row in rows.splitlines():
            pane_id, _, preview_for = row.partition("\t")
            if preview_for:
                subprocess.run(
                    ["tmux", *(["-S", self.socket] if self.socket else []), "kill-pane", "-t", pane_id],
                    stderr=subprocess.DEVNULL,
                )

    def poll_snapshot(self) -> None:
        if getattr(self, "self_pane", ""):
            try:
                active = tmux("display-message", "-p", "-t", self.self_pane,
                              "#{pane_active} #{window_active}", socket=self.socket)
            except PanelError:
                self.exit()
                return
            if active != "1 1":
                self.exit()
                return
        try:
            snap = read_snapshot(self.target_pane, socket=self.socket)
        except PanelError:
            self.exit()
            return
        self.dismiss_passive_previews(snap.window_id)
        if snap == self.snapshot:
            return
        self.snapshot = snap
        state_icon = "●" if snap.running == "1" else "○"
        self.query_one("#header-bar", Static).update(f"{state_icon} {snap.title} · 点句直发 / [填]仅粘贴")

        box = self.query_one("#candidates-box", Vertical)
        box.remove_children()
        if snap.running == "1":
            box.mount(Static("当前窗口正在运行回合…", classes="empty-state", markup=False))
        elif snap.status == "working":
            box.mount(Static("正在猜下一问，完成后自动刷出…", classes="empty-state", markup=False))
        elif snap.questions:
            for idx, question in enumerate(snap.questions, 1):
                parity = "row-even" if (idx - 1) % 2 == 0 else "row-odd"
                box.mount(
                    Horizontal(
                        SendCard(f"{idx}.", question, classes="send-card cand-card", id=f"cand-send-{idx}"),
                        InsertPill(question, classes="insert-pill", id=f"cand-ins-{idx}"),
                        classes=f"prompt-row {parity}",
                    )
                )
        elif snap.status == "unavailable":
            box.mount(Static("当前后端未接入候选预测", classes="empty-state", markup=False))
        elif snap.status == "error":
            detail = f": {snap.message}" if snap.message else ""
            box.mount(Static(f"生成失败{detail}（点 ↻重猜 重试）", classes="empty-state", markup=False))
        else:
            box.mount(Static("暂无推荐问题（点 ↻重猜 生成）", classes="empty-state", markup=False))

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
        self.exit()

    def action_close_panel(self) -> None:
        self.exit()

    def action_pick_candidate(self, index: int, send: bool) -> None:
        if self.snapshot and 1 <= index <= len(self.snapshot.questions):
            self.deliver_prompt(self.snapshot.questions[index - 1], send=send)

    def action_regenerate(self) -> None:
        snap = read_snapshot(self.target_pane, socket=self.socket)
        if snap.running == "1":
            self.notify("运行中，等当前回合结束后再重猜", severity="warning")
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
        self.poll_snapshot()


def install_focus_hooks(self_pane: str, sess_id: str, win_id: str,
                        client: str | None, socket: str | None) -> None:
    unhook = (
        f"set-hook -wu -t {win_id} window-pane-changed[96] ; "
        f"set-hook -u -t {sess_id} session-window-changed[96] ; "
        "set-hook -gu client-session-changed[96]"
    )
    close_cmd = f"{unhook} ; kill-pane -t {self_pane}"
    cmds: list[str] = [
        "set-hook", "-w", "-t", win_id, "window-pane-changed[96]",
        f'if-shell -F "#{{!=:#{{pane_id}},{self_pane}}}" "{close_cmd}"',
        ";", "set-hook", "-t", sess_id, "session-window-changed[96]",
        f'if-shell -F "#{{!=:#{{window_id}},{win_id}}}" "{close_cmd}"',
    ]
    if client:
        cmds.extend([
            ";", "set-hook", "-g", "client-session-changed[96]",
            f'if-shell -F "#{{&&:#{{==:#{{client_name}},{client}}},#{{!=:#{{session_id}},{sess_id}}}}}" "{close_cmd}"',
        ])
    cmds.extend([
        ";", "if-shell", "-t", self_pane, "-F", "#{!:#{&&:#{pane_active},#{window_active}}}", close_cmd,
    ])
    tmux(*cmds, socket=socket)


def clear_focus_hooks(sess_id: str, win_id: str, socket: str | None) -> None:
    subprocess.run(
        [
            "tmux", *(["-S", socket] if socket else []),
            "set-hook", "-wu", "-t", win_id, "window-pane-changed[96]",
            ";", "set-hook", "-u", "-t", sess_id, "session-window-changed[96]",
            ";", "set-hook", "-gu", "client-session-changed[96]",
        ],
        stderr=subprocess.DEVNULL,
    )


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
    self_pane = os.environ.get("TMUX_PANE", "")
    sess_id = win_id = ""
    if self_pane:
        sess_id, win_id = tmux("display-message", "-p", "-t", self_pane,
                               "#{session_id} #{window_id}", socket=socket).split()
        install_focus_hooks(self_pane, sess_id, win_id, client, socket)
    try:
        NextQuestionApp(target_pane, socket=socket).run()
    finally:
        if sess_id and win_id:
            clear_focus_hooks(sess_id, win_id, socket)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PanelError as err:
        print(f"next_question_panel: {err}", file=sys.stderr)
        raise SystemExit(1) from err
