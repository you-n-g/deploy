#!/usr/bin/env python3
"""Track interactive agy turns and export the conversation owned by a pane."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "default"))
from history import export


TRANSCRIPT_OPTION = "@tma_agy_transcript"
TRACKER = Path(__file__).resolve().parents[2] / "script/track_ai_agent_state.sh"
USER_REQUEST = re.compile(r"\A<USER_REQUEST>\n(.*?)\n</USER_REQUEST>(?:\n|\Z)", re.S)
SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PRINT_FLAGS = {b"-p", b"--print", b"--prompt"}


def tmux(*args):
    return subprocess.check_output(["tmux", *args], text=True).strip()


def linux_process(pid):
    name, fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)
    return name.split(" (", 1)[1], fields.split()


def agy_ancestor():
    pid = os.getppid()
    while pid > 1:
        if sys.platform == "linux":
            name, fields = linux_process(pid)
            parent = fields[1]
        else:
            parent, name = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "ppid=,comm="], text=True
            ).strip().split(maxsplit=1)
        if Path(name).name == "agy":
            return str(pid)
        pid = int(parent)
    return ""


def owns_interactive_pane(pane, pid):
    if sys.platform != "linux":
        return pid == os.environ.get("TMA_AGY_PID")

    _, fields = linux_process(pid)
    process_group, foreground_group = fields[2], fields[5]
    if process_group != foreground_group:
        return False

    proc = Path(f"/proc/{pid}")
    args = (proc / "cmdline").read_bytes().split(b"\0")[1:]
    if any(arg.partition(b"=")[0] in PRINT_FLAGS for arg in args):
        return False

    # The CLI redirects stdout and stderr to its own log in interactive mode.
    tty = tmux("display-message", "-p", "-t", pane, "#{pane_tty}")
    return os.path.samefile(proc / "fd/0", tty)


def hook():
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return
    pid = agy_ancestor()
    if not pid or not owns_interactive_pane(pane, pid):
        return

    event = json.load(sys.stdin)
    name = event["hookEventName"]
    conversation = event["conversationId"]
    if sys.platform == "linux":
        active = presence_locks(pid)
        if not any(path.stem == conversation for path in active):
            return  # An internal conversation does not own this pane.

    binding = json.dumps({"session_id": conversation, "path": event["transcriptPath"]})
    if tmux("show-option", "-pqv", "-t", pane, TRANSCRIPT_OPTION) != binding:
        tmux("set-option", "-p", "-t", pane, TRANSCRIPT_OPTION, binding)

    env = dict(os.environ, AI_AGENT_STATE_SOURCE=f"agy-hook:{name}")
    env.pop("AI_AGENT_PROMPT", None)
    if name == "PreInvocation":
        if event["invocationNum"] == 0:
            env.update(AI_AGENT_PROMPT=event.get("lastUserInput", ""),
                       AI_AGENT_SESSION_ID=conversation, AI_AGENT_CWD=event["cwd"])
        elif tmux("show-option", "-pqv", "-t", pane, "@ai_agent_running") == "1":
            return
        state = "running"
    elif name == "Stop":
        state = "idle" if event["fullyIdle"] else "background"
    else:
        raise ValueError(f"unexpected agy hook {name}")
    subprocess.run([TRACKER, state, pane], env=env, stdout=sys.stderr, check=True)


def presence_locks(pid):
    paths = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            path = fd.readlink()
        except FileNotFoundError:
            continue  # agy closed the handle after the directory was listed.
        if path.parent.name == "presence" and path.suffix == ".lock" and SESSION_ID.fullmatch(path.stem):
            paths.add(path)
    return paths


def conversation_lock(pane, pid):
    if sys.platform != "linux":
        raise ValueError("agy session lookup needs Linux /proc")
    paths = presence_locks(pid)
    if len(paths) != 1:
        raise ValueError(f"Expected one active agy conversation in {pane}, found {len(paths)}")
    return paths.pop()


def transcript_path(pane, lock):
    raw = tmux("show-option", "-pqv", "-t", pane, TRANSCRIPT_OPTION)
    binding = json.loads(raw) if raw else {}
    if binding.get("session_id") == lock.stem:
        return Path(binding["path"]).expanduser()
    # A resumed conversation has its native lock before its first hook.
    return lock.parents[1] / "brain" / lock.stem / ".system_generated/logs/transcript_full.jsonl"


def messages(records):
    for record in records:
        content = record.get("content")
        if not content:
            continue
        if record["type"] == "USER_INPUT":
            wrapped = USER_REQUEST.match(content)
            yield "User", record["created_at"], wrapped[1] if wrapped else content
        elif record["type"] == "PLANNER_RESPONSE" and record["status"] == "DONE":
            yield "Assistant", record["created_at"], content


def main():
    operation = sys.argv[1]
    if operation == "hook":
        hook()
        print("{}")
    else:
        pane, pid = sys.argv[2:]
        lock = conversation_lock(pane, pid)
        if operation == "id":
            print(lock.stem)
        else:
            export(transcript_path(pane, lock), "agy", lock.stem, pane, operation, messages)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"agy TMA: {error}")
