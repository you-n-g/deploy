"""Maintain the pane list and switch history in the shared TMA ledger.

Open ~/farside/llm/skills/tma-backend-switch/handoffs/tma-backend-switch.md
to view the default ledger. switch_backend.sh passes that path to this helper
and accepts --doc FILE or TMA_HANDOFF_DOC to use a different ledger.
"""

import os
from pathlib import Path
import re
import stat
import sys
import tempfile


def block(text, name):
    start = rf"^<!-- {name}:BEGIN(?: [^\n]*?)? -->$"
    end = rf"^<!-- {name}:END -->$"
    starts = list(re.finditer(start, text, re.MULTILINE))
    ends = list(re.finditer(end, text, re.MULTILINE))
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() >= ends[0].start():
        raise ValueError(f"Expected one ordered {name}:BEGIN/END pair")
    return starts[0].end() + 1, ends[0].start()


def replace(path, text, start, end, content):
    updated = text[:start] + content + text[end:]
    if updated == text:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as pending:
        temp_path = Path(pending.name)
        try:
            os.fchmod(pending.fileno(), stat.S_IMODE(path.stat().st_mode))
            pending.write(updated)
            pending.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def main():
    operation, path_arg, *args = sys.argv[1:]
    if operation == "init":
        path = Path(path_arg)
        if path.exists():
            return
        previous = Path(args[0]) if args else None
        if previous is not None and previous.is_file():
            text = previous.read_text(encoding="utf-8")
            block(text, "TMA-SWITCHES")
            block(text, "TMA-PANES")
            previous.rename(path)
            previous.symlink_to(path.name)
            return
        with path.open("x", encoding="utf-8") as stream:
            stream.write(
                "# TMA 后端切换\n\n## 当前 TMA 清单\n\n"
                "<!-- TMA-PANES:BEGIN -->\n<!-- TMA-PANES:END -->\n\n"
                "## 切换记录\n\n<!-- TMA-SWITCHES:BEGIN -->\n"
                "| 时间 | pane | 位置 | 窗口 | 从 | 从 session | 到 | 到 session | 回退命令 |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "<!-- TMA-SWITCHES:END -->\n"
            )
        return
    path = Path(path_arg).resolve(strict=True)
    text = path.read_text(encoding="utf-8")
    if operation in ("check", "update"):
        start, end = block(text, "TMA-PANES")
        current = sys.stdin.read()
        if operation == "update":
            replace(path, text, start, end, current)
        elif text[start:end] != current:
            sys.exit(f"stale: {path} (run tma_pane_list.sh --update)")
        else:
            print(f"in sync: {path}")
        return
    start, end = block(text, "TMA-SWITCHES")
    block(text, "TMA-PANES")
    if operation == "append":
        replace(path, text, start, end, text[start:end].rstrip("\n") + "\n" + args[0] + "\n")
    elif not os.access(path.parent, os.W_OK):
        raise ValueError(f"Handoff directory is not writable: {path.parent}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"Cannot use TMA handoff: {error}")
