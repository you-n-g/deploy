#!/usr/bin/env python3
"""Show a timed Pomodoro notification in the active client's bottom-right corner."""

import os
from pathlib import Path
import subprocess
import sys
import time


DURATION = 5
BACKGROUND = "bg=colour235,fg=colour255"
BORDER = "fg=colour110"
FLOAT_HELPER = Path(__file__).resolve().parents[1] / "script/new_float_pane.sh"


def show(socket, lines):
    def tmux(*args):
        return subprocess.check_output(["tmux", "-S", socket, *args], text=True).rstrip("\n")

    viewers = tmux(
        "list-clients", "-f", "#{&&:#{!:#{client_readonly}},#{!:#{client_control_mode}}}",
        "-F", "#{client_activity}\t#{pane_id}\t#{window_width}\t#{window_height}",
    ).splitlines()
    if not viewers:
        return
    _, pane, columns, rows = max(
        (line.split("\t") for line in viewers), key=lambda viewer: int(viewer[0])
    )
    columns, rows = int(columns), int(rows)
    width = min(38, columns - 1)
    height = len(lines) + 2
    if width < 3 or rows < height:
        return

    renderer = [sys.executable, str(Path(__file__).resolve())]
    floating = subprocess.run([
        FLOAT_HELPER, "--above-zoom", pane, "-d", "-s", BACKGROUND, "-R", BORDER,
        "-x", str(width), "-y", str(height), "-X", str(columns - width - 1),
        "-Y", str(rows - height), *renderer, "--render", *lines,
    ], env=dict(os.environ, TMUX=f"{socket},0,0"), capture_output=True, text=True)

    if floating.returncode == 3:
        return
    if floating.returncode:
        raise SystemExit(floating.stderr.strip() or "Could not create the Pomodoro notification")

    float_pane = floating.stdout.strip()
    tmux("set-option", "-pq", "-t", float_pane, "remain-on-exit", "off", ";",
         "set-option", "-pq", "-t", float_pane, "@jump-history-skip", "1")


def render(lines):
    heading, *details = lines
    body = "\n".join(f" {line}" for line in details)
    print(f"\033[?25l\033[?7l\033[1m {heading}\033[0m\n{body}", end="", flush=True)
    time.sleep(DURATION)


if __name__ == "__main__":
    action, *lines = sys.argv[1:]
    if action == "--render":
        render(lines)
    else:
        show(action, lines)
