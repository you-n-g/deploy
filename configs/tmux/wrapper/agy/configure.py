#!/usr/bin/env python3
"""Install the agy TMA hooks and seed the CLI defaults."""

import json
from pathlib import Path
import shlex
from tempfile import NamedTemporaryFile


def set_config_entry(path, key, value, *, overwrite=False):
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads(path.read_text()) if path.exists() else {}
    if key in config and (not overwrite or config[key] == value):
        return

    config[key] = value
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(config, output, indent=2)
            output.write("\n")
            output.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def install_hooks(path):
    command = shlex.join(["python3", str(Path(__file__).with_name("session.py").resolve()), "hook"])
    registration = {event: [{"command": command}] for event in ("PreInvocation", "Stop")}
    set_config_entry(path, "tma-agy", registration, overwrite=True)


def link_if_absent(target, source):
    if source.exists() and not (target.exists() or target.is_symlink()):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)


def install_statusline(path, script):
    config = json.loads(path.read_text()) if path.exists() else {}
    current = config.get("statusLine")
    if isinstance(current, dict) and current.get("command"):
        return
    set_config_entry(
        path,
        "statusLine",
        {"type": "command", "command": f'bash "{script}"', "enabled": True},
        overwrite=True,
    )


def main():
    home = Path.home()
    gemini = home / ".gemini"
    install_hooks(gemini / "config/hooks.json")
    settings = gemini / "antigravity-cli/settings.json"
    set_config_entry(settings, "model", "Gemini 4 Neon (High)")
    set_config_entry(settings, "toolPermission", "always-proceed")
    deploy = Path(__file__).resolve().parents[4]
    set_config_entry(settings, "editor", str(deploy / "helper_scripts/bin/vim-fast"))
    install_statusline(settings, deploy / "configs/llm/statusline-command.sh")
    link_if_absent(gemini / "GEMINI.md", home / "farside/AGENTS.md")
    skills = deploy / "configs/llm/merged-skills"
    link_if_absent(gemini / "antigravity-cli/skills", skills)


if __name__ == "__main__":
    main()
