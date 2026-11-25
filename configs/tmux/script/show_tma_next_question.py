"""Show the current turn's candidate questions in a passive tmux float."""

import json
import os
from pathlib import Path
import select
import shlex
import subprocess
import sys
import tty
import unicodedata


HERE = Path(__file__).resolve()
STATE = "#{@tma_next_question_turn} #{@tma_next_question_enabled} #{@tma_next_question_status} #{@ai_agent_running} #{window_zoomed_flag}"
LAYOUT = ("#{window_width} #{window_height}\t#{@tma_bottom_float_left_percent}\t"
          "#{P:#{?@english_correction,#{pane_left} #{pane_top}|,}}")
VIEWERS = "#{client_name}\t#{window_id}\t#{client_activity}\t#{client_readonly}\t#{client_control_mode}"


def tmux(*args):
    return subprocess.check_output(["tmux", *args], text=True).rstrip("\n")


def question_preview(pane, turn):
    row = tmux("display-message", "-p", "-t", pane,
               STATE + "\t#{window_id}\t" + LAYOUT + "\t#{@tma_next_question}")
    state, _, details = row.partition("\t")
    if state != f"{turn} on ready 0 0":
        return
    window, dimensions, left_percent, corrections, payload = details.split("\t", 4)
    questions = json.loads(payload)["questions"]
    lines = ["下一个问题  ·  Ctrl+G"]
    for index, question in enumerate(questions, 1):
        plain = "".join(char if char.isprintable() else " " for char in question)
        lines.append(f"{index}. {plain}")
    return window, (dimensions, left_percent, corrections), lines


def preview_rect(layout, lines):
    dimensions, left_percent, corrections = layout
    columns, rows = map(int, dimensions.split())
    percent = int(left_percent or 50)
    if not 1 <= percent <= 99:
        raise ValueError("@tma_bottom_float_left_percent must be between 1 and 99")
    # One column at each outer edge and one between the two previews.
    left_width = (columns - 3) * percent // 100
    regions = [(left_width, rows)]
    if corrections:
        edges = [tuple(map(int, edge.split())) for edge in corrections.rstrip("|").split("|")]
        # tmux reports the content origin. Leave a column between borders.
        regions = [(min(left_width, min(left for left, _ in edges) - 3), rows),
                   (columns - 2, min(top for _, top in edges) - 2)]
    widths = [
        sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
            for c in line)
        for line in lines
    ]
    for width, bottom in regions:
        if width < 22:
            continue
        inner = width - 3
        height = 2 + sum((cells + inner - 1) // inner for cells in widths)
        if height < bottom:
            return width, height, 1, bottom - height


def show(pane, turn):
    preview = question_preview(pane, turn)
    if preview is None:
        return
    _, layout, lines = preview
    rect = preview_rect(layout, lines)
    if rect is None:
        return
    width, height, x, y = map(str, rect)
    command = shlex.join([sys.executable, str(HERE), "--hold", pane, turn, width, height, x, y])
    result = subprocess.run([
        HERE.with_name("new_float_pane.sh"), "--skip-if-zoomed", pane, "-d",
        "-x", width, "-y", height, "-X", x, "-Y", y, command,
    ], stdout=subprocess.PIPE, text=True)
    if result.returncode == 3:
        return
    result.check_returncode()
    floating = result.stdout.strip()
    tmux("set-option", "-pq", "-t", floating, "@jump-history-skip", "1", ";",
         "set-option", "-pq", "-t", floating, "@tma_next_question_preview", pane)


def move_preview(pane, rect):
    width, height, x, y = map(str, rect)
    tmux("resize-pane", "-t", pane, "-x", width, "-y", height, ";",
         "move-pane", "-t", pane, "-X", x, "-Y", y)


def hold(pane, turn, *initial_rect):
    preview = question_preview(pane, turn)
    if preview is None:
        return
    window, layout, lines = preview
    rect = preview_rect(layout, lines)
    if rect is None:
        return
    floating = os.environ["TMUX_PANE"]
    if rect != tuple(map(int, initial_rect)):
        move_preview(floating, rect)
    tty.setcbreak(sys.stdin.fileno())
    text = "\033[H\033[J\033[?25l\033[1m" + lines[0] + "\033[0m\n" + "\n".join(lines[1:])
    print(text, end="", flush=True)
    seen = {}
    while True:
        context, _, clients = tmux("display-message", "-p", "-t", pane,
                                  STATE + " #{window_id}\t" + LAYOUT, ";",
                                  "list-clients", "-F", VIEWERS).partition("\n")
        state, *current_layout = context.split("\t")
        if state != f"{turn} on ready 0 0 {window}":
            return
        viewing = {}
        for row in clients.splitlines():
            client, target, activity, readonly, control = row.split("\t")
            if target == window and readonly == "0" and control == "0":
                if client in seen and seen[client] != activity:
                    return
                viewing[client] = activity
        seen = viewing
        if tuple(current_layout) != layout:
            layout = tuple(current_layout)
            updated = preview_rect(layout, lines)
            if updated is None:
                return
            if updated != rect:
                move_preview(floating, updated)
                rect = updated
                print(text, end="", flush=True)
        # Input still goes directly to the focused pane. Treat the first
        # observation after a visit as a baseline, like English Correction.
        if select.select([sys.stdin], [], [], 0.1 if seen else 0.5)[0]:
            return


if __name__ == "__main__":
    if sys.argv[1] == "--hold":
        hold(*sys.argv[2:])
    else:
        show(*sys.argv[1:])
