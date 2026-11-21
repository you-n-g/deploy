"""Set the initial DSH TUI permission preference."""

from pathlib import Path


def seed_permission_default():
    path = Path.home() / '.dsh-tui/permission.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('x', encoding='utf-8') as handle:
            handle.write('{"permission": "danger-full-access"}\n')
    except FileExistsError:
        return


if __name__ == '__main__':
    seed_permission_default()
