#!/usr/bin/env python3
"""Export the exact DSH session held by a pane, excluding harness messages."""

import json
from pathlib import Path
import subprocess
import sys

from session import find_session_locks

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "default"))
from history import export_rows, text_content, unique_log


def messages(rows):
    for event in rows:
        if event["type"] == "user/message":
            message = event["data"]
            if message["source"]["kind"] != "user":
                continue
            role = "user"
        elif event["type"] == "assistant/message":
            message = event["data"]["message"]
            role = "assistant"
        else:
            continue
        text = text_content(message["content"])
        if text.strip():
            yield role, "", text


def main():
    pid, pane, session, format = sys.argv[1:]
    root = Path(dict(find_session_locks(pid))[session])
    path = unique_log(root.glob(f"*/{session}/session.v4.jsonl.zstd"), f"DSH session {session}")
    data = subprocess.check_output(["zstd", "-dc", str(path)])
    rows = [json.loads(line) for line in data.split(b"\n") if line]
    if rows[0]["id"] != session:
        raise ValueError(f"DSH log header does not match {session}")
    export_rows(path, "dsh", session, pane, format, messages, data, rows)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Cannot export DSH history: {error}")
