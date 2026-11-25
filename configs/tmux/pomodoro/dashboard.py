#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "textual>=8.2,<9",
# ]
# ///
"""Pomodoro control panel for the current tmux server."""

from argparse import ArgumentParser
import math
import subprocess
import time

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, ProgressBar, Static, Switch, TabbedContent, TabPane

from pomodoro import FocusSummary, LOG_ERROR, Pomodoro, PomodoroError, format_countdown


FIELDS = (
    ("focus-seconds", "专注时长（秒）"),
    ("break-seconds", "休息时长（秒）"),
    ("note", "Daily note 路径"),
    ("timezone", "时区"),
)


class Dashboard(App[None]):
    TITLE = "Pomodoro"
    BINDINGS = [
        Binding("1", "show_tab('timer')", "计时"),
        Binding("2", "show_tab('settings')", "设置"),
        Binding("3", "show_tab('stats')", "统计"),
        Binding("f", "control('focus')", show=False),
        Binding("b", "control('break')", show=False),
        Binding("p", "control('toggle')", show=False),
        Binding("x", "control('cancel')", show=False),
        Binding("r", "control('retry')", show=False),
        Binding("q,escape", "quit", "关闭"),
    ]
    CSS = """
    TabbedContent { height: 1fr; }
    VerticalScroll { padding: 1 2; }
    #clock { height: 3; content-align: center middle; text-style: bold; color: $accent; }
    #progress { height: 1; align-horizontal: center; }
    #controls { height: auto; align-horizontal: center; margin: 1 0; }
    #controls Button { min-width: 9; margin: 0 1 0 0; }
    #feedback { height: auto; color: $warning; margin: 0 0 1 0; }
    #stats-summary { height: auto; margin: 1 2; }
    #stats-table { height: 1fr; margin: 0 2 1 2; }
    .setting { height: 3; margin-bottom: 1; }
    .setting Label { width: 20; height: 3; content-align: left middle; }
    .setting Input { width: 1fr; }
    """

    def __init__(self, backend: Pomodoro) -> None:
        super().__init__()
        self.backend = backend
        self.stats_rows: list[FocusSummary] | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent():
            with TabPane("计时", id="timer"):
                with VerticalScroll():
                    yield Static(id="clock", markup=False)
                    yield ProgressBar(total=1, show_eta=False, show_percentage=False, id="progress")
                    with Horizontal(id="controls"):
                        yield Button("专注 (f)", id="focus", variant="primary")
                        yield Button("休息 (b)", id="break")
                        yield Button("暂停 (p)", id="toggle")
                        yield Button("取消 (x)", id="cancel")
                        yield Button("重试 (r)", id="retry")
                    yield Static(id="feedback", markup=False)
            with TabPane("设置", id="settings"):
                with VerticalScroll():
                    for field, label in FIELDS:
                        with Horizontal(classes="setting"):
                            yield Label(label)
                            yield Input(self.backend.option(f"@pomodoro-{field}"), id=field)
                    with Horizontal(classes="setting"):
                        yield Label("自动开始休息")
                        yield Switch(value=self.backend.auto_start_enabled("break"), id="auto-break")
                    with Horizontal(classes="setting"):
                        yield Label("自动开始下一轮专注")
                        yield Switch(value=self.backend.auto_start_enabled("focus"), id="auto-focus")
                    yield Button("保存设置", id="save", variant="primary")
            with TabPane("统计", id="stats"):
                yield Static(id="stats-summary", markup=False)
                yield DataTable(id="stats-table", cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#stats-table", DataTable).add_columns("开始", "结束", "时长", "提交数")
        self.backend.ensure_service()
        self.refresh_timer()
        self.set_interval(0.5, self.refresh_timer)

    def refresh_timer(self) -> None:
        running = self.backend.service_running()
        timer = self.backend.timer()
        pending = len(self.backend.pending_logs())
        paused = timer is not None and timer.deadline is None
        count = timer.prompt_count(self.backend.user_prompt_count()) if timer else None
        if timer is None:
            clock = "空闲"
            total, elapsed = 1, 0
        else:
            remaining = timer.remaining(time.monotonic())
            countdown = format_countdown(math.ceil(remaining))
            label = "🍅 专注" if timer.mode == "focus" else "☕ 休息"
            pause = "（暂停）" if paused else ""
            clock = f"{label}{pause}  {countdown}"
            if count is not None:
                clock += f"  ·  {count} 条"
            total, elapsed = timer.duration, timer.duration - remaining
        self.query_one("#clock", Static).update(clock)
        self.query_one("#progress", ProgressBar).update(total=total, progress=elapsed)

        self.query_one("#focus", Button).disabled = not running or timer is not None or pending > 0
        self.query_one("#break", Button).disabled = not running or timer is not None
        toggle = self.query_one("#toggle", Button)
        toggle.label = "继续 (p)" if paused else "暂停 (p)"
        toggle.disabled = timer is None
        self.query_one("#cancel", Button).disabled = timer is None
        self.query_one("#retry", Button).disabled = not pending

        feedback = []
        if not running:
            feedback.append("后台计时服务未运行。重新打开面板可启动服务。")
        if pending:
            feedback.append(f"{pending} 条记录待写入 Daily note")
            if error := self.backend.option(LOG_ERROR):
                feedback.append(error)
        self.query_one("#feedback", Static).update("\n".join(feedback))
        if self.query_one(TabbedContent).active == "stats":
            self.refresh_stats(count, timer is not None and timer.mode == "break")

    def refresh_stats(self, count: int | None, on_break: bool) -> None:
        summary = self.query_one("#stats-summary", Static)
        table = self.query_one("#stats-table", DataTable)
        parts = []
        if count is not None:
            parts.append(f"{'上一轮' if on_break else '本轮'} {count} 条")
        try:
            rows = self.backend.today_focus()
        except (OSError, UnicodeError, PomodoroError) as error:
            summary.update("\n".join([*parts, f"读取 Daily note 失败（{error}）"]))
            table.clear()
            self.stats_rows = None
            return

        known = [row.prompts for row in rows if row.prompts is not None]
        parts.extend([f"今日完成 {len(rows)} 轮", f"已记录 {sum(known)} 条"])
        if missing := len(rows) - len(known):
            parts.append(f"{missing} 轮缺少提交数")
        summary.update("  ·  ".join(parts))
        if rows != self.stats_rows:
            table.clear()
            for row in rows:
                table.add_row(
                    row.started.strftime("%H:%M"), row.finished.strftime("%H:%M"),
                    row.duration, "—" if row.prompts is None else str(row.prompts),
                )
            self.stats_rows = rows

    def action_show_tab(self, tab: str) -> None:
        self.query_one(TabbedContent).active = tab

    def action_control(self, action: str) -> None:
        if self.query_one(TabbedContent).active != "timer" or self.query_one(f"#{action}", Button).disabled:
            return
        try:
            self.backend.execute(action)
        except (PomodoroError, subprocess.CalledProcessError) as error:
            self.notify(str(error), severity="error")
        self.refresh_timer()

    def save(self) -> None:
        values = [self.query_one(f"#{field}", Input).value for field, _ in FIELDS]
        try:
            self.backend.configure(
                *values,
                auto_break=self.query_one("#auto-break", Switch).value,
                auto_focus=self.query_one("#auto-focus", Switch).value,
            )
        except (PomodoroError, subprocess.CalledProcessError) as error:
            self.notify(str(error), severity="error")
            return
        self.notify("设置已保存")

    @on(Button.Pressed)
    def handle_button(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.save()
        else:
            self.action_control(event.button.id)

    @on(Input.Submitted)
    def save_from_input(self) -> None:
        self.save()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("socket")
    Dashboard(Pomodoro(parser.parse_args().socket)).run()
