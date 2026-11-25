"""Normalize logged prompts and recognize text submitted by the user."""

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


def normalize_prompt(raw):
    text = SKILL_BLOCK_RE.sub(lambda match: f"/skill:{match[1]}\n", raw or "").strip()
    if text.startswith("[Quoted message from") and "\n\n\n" in text:
        text = text.split("\n\n\n", 1)[1].strip()
    return text


def is_genuine_user_text(text):
    stripped = text.strip()
    if not stripped or stripped.startswith(AUTO_PREFIXES):
        return False
    if any(line.lstrip().startswith("⟦TMA⟧") for line in stripped.splitlines()):
        return False
    return not (stripped.startswith("/goal") and "你是 developer" in stripped)


if __name__ == "__main__":
    print(int(is_genuine_user_text(normalize_prompt(sys.stdin.read()))))
