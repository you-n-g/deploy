#!/usr/bin/env python3
"""Run one Pomodoro timer per tmux server and log completed focus and breaks."""

from argparse import ArgumentParser
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


WAXING_MOONS = "🌑🌒🌓🌔🌕"
WANING_MOONS = "🌕🌖🌗🌘🌑"
STATE = "@pomodoro-state"
STATUS = "@pomodoro-status"
PENDING_LOG = "@pomodoro-pending-log"
LOG_ERROR = "@pomodoro-log-error"
SERVICE_PID = "@pomodoro-service-pid"
TIMER_CHANGED = "pomodoro-timer-changed"
USER_PROMPT_COUNT = "@ai_agent_user_prompt_count"
LOG_FIELD = re.compile(r"\((pomodoro|begin|end|duration|prompts)::\s*([^)]*)\)")


class PomodoroError(Exception):
    pass


class LogError(PomodoroError):
    pass


def parse_duration(raw, option):
    if not raw.isascii() or not raw.isdecimal() or int(raw) <= 0:
        raise PomodoroError(f"{option} 需要正整数秒数（当前为 {raw!r}）")
    return int(raw)


def format_countdown(seconds):
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


def daily_date(local_time):
    return (local_time - timedelta(hours=3)).date()


def note_for_time(template, timezone_name, timestamp):
    try:
        timezone = ZoneInfo(timezone_name)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise PomodoroError(f"无效的时区（{timezone_name!r}）") from error
    end = datetime.fromtimestamp(timestamp, timezone)
    note = Path(daily_date(end).strftime(template)).expanduser()
    if note.suffix.lower() != ".md" or not note.is_absolute() or not note.parent.is_dir():
        raise PomodoroError(f"笔记路径需要指向现有目录下的 Markdown 文件（当前为 {note}）")
    return note, end


@dataclass
class Timer:
    id: str
    mode: str
    duration: int
    started: float
    deadline: float | None
    paused_remaining: float = 0
    auto_break_seconds: int | None = None
    focus_prompt_start: int | None = None
    focus_had_prompt: bool | None = None
    focus_prompt_count: int | None = None

    @classmethod
    def from_state(cls, state):
        fields = json.loads(state)
        # A previous running segment has an exact baseline unless a prior
        # pause collapsed its accumulated count to the old boolean.
        if fields["mode"] == "focus" and "focus_prompt_count" not in fields:
            previous = fields.get("focus_had_prompt")
            if previous is False or (previous is None and fields.get("focus_prompt_start") is not None):
                fields["focus_prompt_count"] = 0
        return cls(**fields)

    def prompt_count(self, current_count):
        if self.focus_prompt_count is None or self.focus_prompt_start is None:
            return self.focus_prompt_count
        return self.focus_prompt_count + current_count - self.focus_prompt_start

    def remaining(self, now):
        if self.deadline is None:
            return self.paused_remaining
        return max(0, self.deadline - now)

    def status(self, now, current_count):
        seconds = math.ceil(self.remaining(now))
        countdown = format_countdown(seconds)
        count = self.prompt_count(current_count)
        if count is not None:
            countdown += f"💬{count}"
        if self.deadline is None:
            return f"#[fg=colour244]⏸{countdown}"
        moons, colour = (WANING_MOONS, "colour110") if self.mode == "break" else (WAXING_MOONS, "colour214")
        phase = min(len(moons) - 1, (self.duration - seconds) * len(moons) // self.duration)
        return f"#[fg={colour}]{moons[phase]}{countdown}"


@dataclass
class SessionLog:
    id: str
    duration: int
    started: float
    finished: float
    mode: str
    prompts: int | None = None


@dataclass(frozen=True)
class FocusSummary:
    started: datetime
    finished: datetime
    duration: str
    prompts: int | None


class Pomodoro:
    def __init__(self, socket):
        self.socket = socket

    def tmux(self, *args):
        return subprocess.check_output(["tmux", "-S", self.socket, *args], text=True).rstrip("\n")

    def option(self, name):
        return self.tmux("show-options", "-gqv", name)

    @contextmanager
    def locked(self):
        with open(self.socket + ".pomodoro.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def apply(self, commands):
        args = []
        for command in commands:
            args.extend((*command, ";"))
        self.tmux(*args[:-1])

    def timer(self):
        state = self.option(STATE)
        return Timer.from_state(state) if state else None

    def pending_logs(self):
        pending = self.option(PENDING_LOG)
        if not pending:
            return []
        entries = json.loads(pending)
        if isinstance(entries, dict):  # The previous format held one focus record.
            entries = [dict(entries, mode="focus")]
        return [SessionLog(**entry) for entry in entries]

    def pending_log_change(self, pending):
        if not pending:
            return ("set-option", "-guq", PENDING_LOG)
        return ("set-option", "-gq", PENDING_LOG, json.dumps([asdict(entry) for entry in pending]))

    def set_timer(self, timer, *, completed=None):
        commands = []
        if completed is not None:
            pending = self.pending_logs()
            pending.append(completed)
            commands.append(self.pending_log_change(pending))
        if timer is None:
            commands.extend([("set-option", "-guq", STATE), ("set-option", "-guq", STATUS)])
        else:
            commands.extend([
                ("set-option", "-gq", STATE, json.dumps(asdict(timer))),
                ("set-option", "-gq", STATUS, timer.status(time.monotonic(), self.user_prompt_count())),
            ])
        commands.append(("wait-for", "-S", TIMER_CHANGED))
        self.apply(commands)

    def message(self, text):
        self.tmux("display-message", "-d", "4000", text)

    def toast(self, lines):
        command = shlex.join([
            sys.executable, str(Path(__file__).with_name("toast.py").resolve()), self.socket, *lines,
        ])
        self.tmux("run-shell", "-b", command)

    def daily_note(self, timestamp):
        return note_for_time(self.option("@pomodoro-note"), self.option("@pomodoro-timezone"), timestamp)

    def today_focus(self):
        note, now = self.daily_note(time.time())
        try:
            content = note.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []

        today = daily_date(now)
        rows = []
        for line in content.splitlines():
            fields = {key: value.strip() for key, value in LOG_FIELD.findall(line)}
            if fields.get("pomodoro") != "WORK" or "begin" not in fields or "end" not in fields:
                continue
            try:
                started = datetime.fromisoformat(fields["begin"])
                finished = datetime.fromisoformat(fields["end"])
            except ValueError:
                continue  # The note can also contain manually entered records.
            if finished.tzinfo is not None:
                finished = finished.astimezone(now.tzinfo)
            if started.tzinfo is not None:
                started = started.astimezone(now.tzinfo)
            if daily_date(finished) != today:
                continue
            raw_count = fields.get("prompts", "")
            count = int(raw_count) if raw_count.isdecimal() else None
            rows.append(FocusSummary(started, finished, fields.get("duration", "—"), count))
        return sorted(rows, key=lambda row: row.finished.replace(tzinfo=None), reverse=True)

    def log_session(self, session):
        note, end = self.daily_note(session.finished)
        begin = datetime.fromtimestamp(session.started, end.tzinfo).strftime("%Y-%m-%d %H:%M")
        end = end.strftime("%Y-%m-%d %H:%M")
        duration = f"{session.duration}s" if session.duration % 60 else f"{session.duration // 60}m"
        icon, kind = ("🍅", "WORK") if session.mode == "focus" else ("🥤", "BREAK")
        block = f"^pomodoro-{session.id}"
        prompts = f" (prompts:: {session.prompts})" if session.prompts is not None else ""
        record = f"- {icon} (pomodoro::{kind}) (duration:: {duration}) (begin:: {begin}) - (end:: {end}){prompts} {block}\n"

        with note.open("a+", encoding="utf-8") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            log.seek(0)
            content = log.read()
            if block in content:
                return
            prefix = "\n" if content and not content.endswith("\n") else ""
            if content and not content.endswith("\n\n") and "(pomodoro::" not in content.splitlines()[-1]:
                prefix += "\n"
            log.write(prefix + record)
            log.flush()

    def write_pending_logs(self):
        pending = self.pending_logs()
        if not pending:
            raise PomodoroError("没有待写入的番茄钟记录。")
        for index, session in enumerate(pending):
            try:
                self.log_session(session)
            except (OSError, UnicodeError, PomodoroError) as error:
                self.tmux("set-option", "-gq", LOG_ERROR, str(error))
                raise LogError(f"写入 Daily note 失败（{error}）。在 Pomodoro 面板重试。") from error
            remaining = pending[index + 1:]
            commands = [self.pending_log_change(remaining)]
            if not remaining:
                commands.append(("set-option", "-guq", LOG_ERROR))
            self.apply(commands)

    def duration(self, mode):
        option = f"@pomodoro-{mode}-seconds"
        return parse_duration(self.option(option), option)

    def auto_start_enabled(self, mode):
        option = f"@pomodoro-auto-{mode}"
        value = self.option(option)
        if value not in ("on", "off"):
            raise PomodoroError(f"{option} 需为 on 或 off（当前为 {value!r}）")
        return value == "on"

    def configure(self, focus, rest, note, timezone, *, auto_break, auto_focus):
        focus = parse_duration(focus, "专注时长")
        rest = parse_duration(rest, "休息时长")
        note_for_time(note, timezone, time.time())
        with self.locked():
            self.apply([
                ("set-option", "-gq", "@pomodoro-focus-seconds", str(focus)),
                ("set-option", "-gq", "@pomodoro-break-seconds", str(rest)),
                ("set-option", "-gq", "@pomodoro-note", note),
                ("set-option", "-gq", "@pomodoro-timezone", timezone),
                ("set-option", "-gq", "@pomodoro-auto-break", "on" if auto_break else "off"),
                ("set-option", "-gq", "@pomodoro-auto-focus", "on" if auto_focus else "off"),
            ])

    def user_prompt_count(self):
        return int(self.option(USER_PROMPT_COUNT) or "0")

    def focus_received_prompt(self, timer, counter):
        return bool(timer.focus_prompt_count or timer.focus_had_prompt) or (
            timer.focus_prompt_start is not None and counter > timer.focus_prompt_start
        )

    def start(self, mode, *, duration=None, completed=None, focus_had_prompt=None, focus_prompt_count=None):
        if duration is None:
            duration = self.duration(mode)
        auto_break = self.duration("break") if mode == "focus" and self.auto_start_enabled("break") else 0
        prompt_start = self.user_prompt_count() if mode == "focus" else None
        self.set_timer(
            Timer(
                uuid4().hex, mode, duration, time.time(), time.monotonic() + duration,
                auto_break_seconds=auto_break,
                focus_prompt_start=prompt_start,
                focus_had_prompt=focus_had_prompt,
                focus_prompt_count=0 if mode == "focus" else focus_prompt_count,
            ),
            completed=completed,
        )

    def complete(self, timer):
        finished = time.time() - (time.monotonic() - timer.deadline)
        counter = self.user_prompt_count() if timer.mode == "focus" else 0
        count = timer.prompt_count(counter) if timer.mode == "focus" else None
        session = SessionLog(timer.id, timer.duration, timer.started, finished, timer.mode, prompts=count)
        auto_break = 0
        title = "☕ 休息结束"
        if timer.mode == "focus":
            auto_break = timer.auto_break_seconds
            if auto_break is None:  # A focus timer started before the service was installed.
                auto_break = self.duration("break")
            title = "🍅 专注完成"
        lines = [title]
        if auto_break:
            self.start(
                "break", duration=auto_break, completed=session,
                focus_had_prompt=self.focus_received_prompt(timer, counter), focus_prompt_count=count,
            )
            lines.append(f"休息已开始 · {format_countdown(auto_break)}")
        else:
            self.set_timer(None, completed=session)
        try:
            self.write_pending_logs()
        except LogError:
            lines.append("日记写入失败 · 在面板重试")
        else:
            if timer.mode == "break" and timer.focus_had_prompt is not None and self.auto_start_enabled("focus"):
                if timer.focus_had_prompt:
                    focus_seconds = self.duration("focus")
                    self.start("focus", duration=focus_seconds)
                    lines.append(f"专注已开始 · {format_countdown(focus_seconds)}")
                else:
                    lines.append("上一轮未提交 prompt · 循环已停止")
            elif not auto_break:
                lines.append("已写入 Daily note")
        self.toast(lines)

    def control(self, action):
        if action == "retry":
            self.write_pending_logs()
            self.message("番茄钟记录已写入 Daily note")
            return
        timer = self.timer()
        if action == "cancel":
            self.set_timer(None)
            return

        now = time.monotonic()
        if timer is not None and timer.deadline is not None and timer.deadline <= now:
            self.complete(timer)
            if action == "toggle" or timer.mode == "focus" or self.timer() is not None:
                return
            timer = None

        if action == "toggle":
            if timer is None:
                raise PomodoroError("当前没有计时。")
            if timer.deadline is None:
                if timer.mode == "focus":
                    timer.focus_prompt_start = self.user_prompt_count()
                timer.deadline = now + timer.paused_remaining
                self.set_timer(timer)
            else:
                if timer.mode == "focus":
                    counter = self.user_prompt_count()
                    timer.focus_had_prompt = self.focus_received_prompt(timer, counter)
                    timer.focus_prompt_count = timer.prompt_count(counter)
                    timer.focus_prompt_start = None
                timer.paused_remaining = timer.remaining(now)
                timer.deadline = None
                self.set_timer(timer)
            return

        if timer is not None:
            raise PomodoroError("已有计时。")
        if not self.service_running():
            raise PomodoroError("后台计时服务未运行。请重新打开 Pomodoro 面板。")
        if action == "focus":
            if self.option(PENDING_LOG):
                raise PomodoroError("有番茄钟记录待写入。请先重试写入。")
            self.daily_note(time.time())
        self.start(action)

    def execute(self, action):
        with self.locked():
            self.control(action)

    def service_running(self):
        pid = self.option(SERVICE_PID)
        if not pid:
            return False
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return False
        return True

    def ensure_service(self):
        if not self.service_running():
            command = shlex.join([
                sys.executable, str(Path(__file__).resolve()), self.socket,
                "serve", self.tmux("display-message", "-p", "#{pid}"),
            ])
            self.tmux("run-shell", "-b", command)

    def step(self, server_pid):
        with self.locked():
            state, shown, counter, pid = self.tmux(
                "display-message", "-p", f"#{{{STATE}}}\n#{{{STATUS}}}\n#{{{USER_PROMPT_COUNT}}}\n#{{pid}}"
            ).split("\n")
            if pid != server_pid:
                return None
            timer = Timer.from_state(state) if state else None
            if timer is None:
                return math.inf
            now = time.monotonic()
            remaining = timer.remaining(now)
            if timer.deadline is not None and not remaining:
                self.complete(timer)
                return 0
            status = timer.status(now, int(counter or "0"))
            if status != shown:
                self.tmux("set-option", "-gq", STATUS, status)
            if timer.deadline is None:
                return math.inf
            return remaining - (math.ceil(remaining) - 1)

    def serve(self, server_pid):
        socket = Path(self.socket)
        lock_path = Path(f"{socket}.pomodoro-service-{server_pid}.lock")
        with lock_path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            try:
                if self.tmux("display-message", "-p", "#{pid}") != server_pid:
                    return
                self.tmux("set-option", "-gq", SERVICE_PID, str(os.getpid()))
                while socket.is_socket():
                    delay = self.step(server_pid)
                    if delay is None:
                        return
                    if delay == math.inf:
                        self.tmux("wait-for", TIMER_CHANGED)
                    else:
                        time.sleep(delay)
            except subprocess.CalledProcessError:
                if socket.is_socket():
                    raise
            finally:
                lock_path.unlink()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("socket")
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("focus", "break", "toggle", "cancel", "retry"):
        actions.add_parser(action)
    service = actions.add_parser("serve")
    service.add_argument("server_pid")
    args = parser.parse_args()

    pomodoro = Pomodoro(args.socket)
    try:
        if args.action == "serve":
            pomodoro.serve(args.server_pid)
        else:
            pomodoro.execute(args.action)
    except PomodoroError as error:
        pomodoro.message(str(error))
        sys.exit(f"pomodoro: {error}")


if __name__ == "__main__":
    main()
