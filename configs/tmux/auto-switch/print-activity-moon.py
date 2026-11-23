#!/usr/bin/env python3
"""Render the working share of the auto-switch sequence as a moon phase."""

import fcntl
import json
from pathlib import Path
import subprocess


AI_LIB = Path(__file__).resolve().parents[1] / "ai/lib.sh"
STATE_OPTION = "@auto-switch-moon-state"


def tmux(*args):
    return subprocess.check_output(["tmux", *args], text=True).rstrip("\n")


def ranked_agents(ranked):
    # Use pane IDs in the sequence and let the shared process detector
    # identify live agents.
    pane_ids = " ".join(pane for pane in ranked if pane.startswith("%") and pane[1:].isdigit())
    in_sequence = "#{m/r:(^| )#{pane_id}( |$)," + pane_ids + "}"
    available = "#{&&:#{!:#{pane_dead}},#{&&:#{==:#{@ai_agent_pending},},#{==:#{@ai_agent_done},}}}"
    rows = subprocess.check_output(
        ["bash", "-ec", 'source "$1"; _ai_pane_rows -a -f "$2"', "activity-moon",
         AI_LIB, "#{&&:" + in_sequence + "," + available + "}"],
        text=True,
    )
    return [line.split("\t", 11) for line in rows.splitlines()]


def update_moon():
    mode = tmux("show-option", "-gqv", "@auto_switch_mode_token")
    if not mode:
        return

    ranked = tmux("show-option", "-gqv", "@auto_switch_ranked_panes").split()
    agents = ranked_agents(ranked) if ranked else []
    scope = [mode, ranked, sorted(pane[3] for pane in agents)]
    active = sum(pane[7] == "1" or pane[8] == "1" for pane in agents)
    total = len(agents)

    raw = tmux("show-option", "-gqv", STATE_OPTION)
    previous = json.loads(raw) if raw else {}
    waning = False
    if previous.get("scope") == scope:
        if active < previous["active"]:
            waning = True
        elif active == previous["active"]:
            waning = previous["waning"]
    state = {"scope": scope, "active": active, "waning": waning}
    if state != previous:
        tmux("set-option", "-gq", STATE_OPTION, json.dumps(state, separators=(",", ":")))

    if not active:
        print("🌑")
    elif active == total:
        print("🌕")
    else:
        phases = "🌘🌗🌖" if waning else "🌒🌓🌔"
        if 8 * active < 3 * total:
            print(phases[0])
        elif 8 * active < 5 * total:
            print(phases[1])
        else:
            print(phases[2])


if __name__ == "__main__":
    # Client refreshes share a locked snapshot and update. The saved trend is
    # scoped to this tmux server and auto-switch run.
    socket = tmux("display-message", "-p", "#{socket_path}")
    with open(socket + ".auto-switch-moon.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        update_moon()
