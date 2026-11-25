"""Normalize and classify prompts for the state tracker and Dashboard.

Inputs
- STDIN — Raw prompt text from the submit hook.
- CLI --metadata — Request the JSON form of the result.
- AI_AGENT_SCHEDULED — Nonempty when the submit hook identifies a scheduled prompt.
- ~/.cc-connect/timers/jobs.json — Known scheduled prompt texts, when present.

Outputs
- STDOUT — 1 for a counted user prompt and 0 otherwise. With --metadata, emit
  JSON with sender, counted and the endpoints of a TMA signature when present.
"""

from __future__ import annotations

import argparse
from collections.abc import Collection
import json
import os
from pathlib import Path
import re
import sys


AUTO_PREFIXES = (
    "<task-notification>",
    "<local-command",
    "<system-reminder>",
    "请关注这个 TMA：",
    "继续watch-target",
    "继续 watch-target",
    "watch-target",
    "watch target",
    "Reply with exactly",
)
SKILL_BLOCK_RE = re.compile(r'<skill\s+name="([^"]+)"[^>]*>.*?</skill>\s*', re.DOTALL)
TMA_SIGNATURE = "⟦TMA⟧"
CONTROL_REPLIES = {"继续", "继续吧", "go on", "goon", "continue", "停", "停下", "停下来", "可以停下来了", "stop"}
CC_TIMER_JOBS = Path.home() / ".cc-connect/timers/jobs.json"


def normalize_prompt(raw: str | None) -> str:
    text = SKILL_BLOCK_RE.sub(lambda match: f"/skill:{match[1]}\n", raw or "").strip()
    if text.startswith("[Quoted message from") and "\n\n\n" in text:
        text = text.split("\n\n\n", 1)[1].strip()
    return text


def is_genuine_user_text(text: str, sender: str | None = "user") -> bool:
    stripped = text.strip()
    if sender != "user" or not stripped or stripped.startswith(AUTO_PREFIXES):
        return False
    if any(line.lstrip().startswith(TMA_SIGNATURE) for line in stripped.splitlines()):
        return False
    return not (stripped.startswith("/goal") and "你是 developer" in stripped)


def scheduled_prompt_texts() -> set[str]:
    try:
        jobs = json.loads(CC_TIMER_JOBS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    return {normalize_prompt(job["prompt"]) for job in jobs}


def is_counted_user_text(
    text: str,
    sender: str | None = "user",
    *,
    scheduled_prompts: Collection[str] | None = None,
) -> bool:
    if not is_genuine_user_text(text, sender) or text.lower().rstrip("。.！!～~ ") in CONTROL_REPLIES:
        return False
    if scheduled_prompts is None:
        scheduled_prompts = scheduled_prompt_texts()
    return text not in scheduled_prompts


def prompt_metadata(raw: str, scheduled: str | None) -> dict[str, str | bool]:
    metadata = {"sender": "schedule" if scheduled else "user"}
    # Slash commands carry the routing signature on the last line.
    for line in (raw.partition("\n")[0], raw.rpartition("\n")[2]):
        if line.startswith(TMA_SIGNATURE):
            metadata["sender"] = "tma"
            sender, arrow, recipient = line[len(TMA_SIGNATURE):].partition("→")
            if arrow:
                if sender.strip():
                    metadata["from"] = sender.strip()
                if recipient.strip():
                    metadata["to"] = recipient.strip()
            break
    counted = is_counted_user_text(normalize_prompt(raw), metadata["sender"])
    return {**metadata, "counted": counted}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", action="store_true")
    args = parser.parse_args()
    metadata = prompt_metadata(sys.stdin.read(), os.environ.get("AI_AGENT_SCHEDULED"))
    print(json.dumps(metadata, ensure_ascii=False) if args.metadata else int(metadata["counted"]))
