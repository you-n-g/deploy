#!/usr/bin/env python3
import argparse
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


WRAPPER_DIR = Path(os.environ.get("TMA_WRAPPER_ROOT") or Path(__file__).resolve().parents[1] / "wrapper")
sys.path.insert(0, str(WRAPPER_DIR / "default"))

FIELD_SEP = "\x1f"
# Everything after a line that is exactly this is free-form note text, kept
# verbatim -- including lines that start with '#', which are comments anywhere
# above it. The note travels with the sequence: it lives in NOTE_OPTION while
# the sequence is active, and sequence.sh folds it into the saved snapshot.
NOTE_SEPARATOR = "---"
NOTE_OPTION = "@auto_switch_ranked_panes_note"
RANKED_OPTION = "@auto_switch_ranked_panes"
# A disk mirror of NOTE_OPTION, so the note survives a tmux crash: whenever the
# option is empty (as it is in a fresh tmux), the editor loads this copy.
NOTE_BACKUP = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "tmux/auto-switch-note.md"
PANE_FORMAT = FIELD_SEP.join(
    [
        "#{pane_id}",
        "#{window_id}",
        "#{session_name}",
        "#{window_name}",
        "#{pane_index}",
        "#{pane_current_path}",
        "#{@ai_agent_unread}",
        "#{@ai_agent_running}",
        "#{@ai_agent_background}",
        "#{@ai_agent_pending}",
        "#{@ai_agent_done}",
        "#{@ai_agent_woke}",
        "#{pane_pid}",
        "#{@tma_switch_name}",
        "#{@tma_pi_session}",
        "#{@ai_agent_attribute}",
    ]
)


def tmux_output(*args: str) -> str:
    return subprocess.check_output(["tmux", *args], universal_newlines=True)


def tmux_run(*args: str) -> None:
    subprocess.run(["tmux", *args], check=True)


def read_note() -> str:
    result = subprocess.run(
        ["tmux", "show-option", "-gqv", NOTE_OPTION],
        stdout=subprocess.PIPE,
        universal_newlines=True,
    )
    return result.stdout.strip("\n")


def active_note() -> str:
    """The active sequence's note. An empty option falls back to the disk copy:
    after a tmux crash the option is gone but the copy still holds the note."""
    return note_with_backup(read_note())


def note_with_backup(note: str) -> str:
    if not note and NOTE_BACKUP.exists():
        note = NOTE_BACKUP.read_text().strip("\n")
    return note


def write_note(note: str) -> None:
    """Set the option and its disk copy together, so the copy only ever holds the
    note that is active. Clearing the note removes the copy too; otherwise the
    next editor open would bring a deliberately dropped note back."""
    note = note.strip("\n")
    if note:
        tmux_run("set-option", "-gq", NOTE_OPTION, note)
        NOTE_BACKUP.parent.mkdir(parents=True, exist_ok=True)
        tmp = NOTE_BACKUP.with_name(NOTE_BACKUP.name + ".tmp")
        tmp.write_text(note + "\n")
        os.replace(tmp, NOTE_BACKUP)
    else:
        subprocess.run(["tmux", "set-option", "-guq", NOTE_OPTION])
        if NOTE_BACKUP.exists():
            NOTE_BACKUP.unlink()


def encode_note(note: str) -> str:
    # The saved-snapshot option is one snapshot per line, so a note has to
    # survive as a single field: escape first, then the newlines it contains.
    return note.strip("\n").replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


def decode_note(encoded: str) -> str:
    out = []
    index = 0
    while index < len(encoded):
        char = encoded[index]
        if char != "\\" or index + 1 >= len(encoded):
            out.append(char)
            index += 1
            continue
        nxt = encoded[index + 1]
        out.append({"n": "\n", "t": "\t", "\\": "\\"}.get(nxt, "\\" + nxt))
        index += 2
    return "".join(out)


def strip_tmux_format(text: str) -> str:
    text = re.sub(r"#\[[^\]]*\]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def display_width(text: str) -> int:
    width = 0
    for char in text:
        if unicodedata.east_asian_width(char) in {"F", "W"}:
            width += 2
        else:
            width += 1
    return width


def pad_display(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def state_label(unread: str, running: str, background: str, pending: str, done: str, woke: str) -> str:
    if pending:
        return "pending"
    if background == "1" and unread == "1":
        return "background+unread"  # background work going, a turn unread
    if background == "1":
        return "background"
    if running == "1":
        return "running"
    if done == "1":
        return "done"
    if unread == "1" and woke == "1":
        return "woke"  # unread because it was released from pending
    if unread == "1":
        return "unread"
    return "idle"


def pending_reason(pending: str) -> str:
    if pending == "1":
        return "/"
    return pending


def load_panes() -> Dict[str, Dict[str, str]]:
    return parse_panes(tmux_output("list-panes", "-a", "-F", PANE_FORMAT))


def parse_panes(output: str) -> Dict[str, Dict[str, str]]:
    rows: Dict[str, Dict[str, str]] = {}
    for line in output.splitlines():
        parts = line.split(FIELD_SEP, 15)
        if len(parts) != 16 or not parts[0]:
            continue
        (
            pane_id,
            window_id,
            session_name,
            window_name,
            pane_index,
            path,
            unread,
            running,
            background,
            pending,
            done,
            woke,
            pid,
            retained_name,
            pi_session,
            attribute,
        ) = parts
        rows[pane_id] = {
            "pane_id": pane_id,
            "window_id": window_id,
            "session_name": session_name,
            "window_name": window_name,
            "pane_index": pane_index,
            "path": path,
            "unread": unread,
            "running": running,
            "background": background,
            "pending": pending,
            "done": done,
            "woke": woke,
            "pid": pid,
            "retained_name": retained_name,
            "pi_session": pi_session,
            "attribute": attribute,
        }
    return rows


def load_session_names(pane_ids: List[str], panes: Dict[str, Dict[str, str]]) -> Dict[str, str]:
    if not pane_ids:
        return {}

    # Only rendering needs this lookup. Reuse the resolver in this process so
    # opening the editor does not have to start another shell and interpreter.
    from session_names import PaneMetadata, sanitize, session_names

    metadata = {}
    for pane_id in pane_ids:
        row = panes[pane_id]
        metadata[pane_id] = PaneMetadata(
            int(row["pid"]), row["window_name"], row["retained_name"], row["pi_session"])
    return {pane_id: sanitize(name) for pane_id, name in session_names(pane_ids, metadata).items()}


def resolve_pane(target: str, panes: Dict[str, Dict[str, str]]) -> str:
    if target in panes:
        return target
    try:
        pane_id = tmux_output("display-message", "-p", "-t", target, "#{pane_id}").strip()
    except subprocess.CalledProcessError:
        return ""
    return pane_id


def normalize_sequence(ranked: str, panes: Optional[Dict[str, Dict[str, str]]] = None) -> str:
    if panes is None:
        panes = load_panes()
    seen: Set[str] = set()
    out: List[str] = []
    for candidate in ranked.split():
        resolved = resolve_pane(candidate, panes)
        if not resolved or resolved in seen:
            continue
        seen.add(resolved)
        out.append(resolved)
    return " ".join(out)


def edit_row(row: Dict[str, str], session_name: str) -> Dict[str, str]:
    window_name = row["window_name"]
    target = f"{row['session_name']}:{window_name}.{row['pane_index']}"
    state = state_label(row["unread"], row["running"], row["background"], row["pending"], row["done"], row["woke"])
    attribute = strip_tmux_format(row["attribute"]) or "no attribute"
    return {
        "pane_id": row["pane_id"],
        "target": target,
        "state": state,
        "path": row["path"],
        "pending": pending_reason(row["pending"]),
        "attribute": attribute,
        "session_name": session_name or "unnamed",
    }


def write_edit_file(
    ranked: str, output_path: str, note: str,
    panes: Optional[Dict[str, Dict[str, str]]] = None,
) -> None:
    if panes is None:
        panes = load_panes()
    pane_ids = ranked.split()
    for pane in pane_ids:
        if pane not in panes:
            raise SystemExit(f"pane missing from current pane list: {pane}")
    session_names = load_session_names(pane_ids, panes)
    rows = [edit_row(panes[pane], session_names[pane]) for pane in pane_ids]

    pane_width = max((display_width(row["pane_id"]) for row in rows), default=0)
    target_width = max((display_width(row["target"]) for row in rows), default=0)
    state_width = max((display_width(row["state"]) for row in rows), default=0)
    path_width = max((display_width(row["path"]) for row in rows), default=0)
    attribute_width = max((display_width(row["attribute"]) for row in rows), default=0)
    session_name_width = max((display_width(row["session_name"]) for row in rows), default=0)

    with open(output_path, "w", encoding="utf-8") as file:
        for row in rows:
            file.write(
                f"{pad_display(row['pane_id'], pane_width)} # "
                f"{pad_display(row['target'], target_width)} | "
                f"{pad_display(row['state'], state_width)} | "
                f"{pad_display(row['path'], path_width)} | "
                f"{pad_display(row['attribute'], attribute_width)} | "
                f"{pad_display(row['session_name'], session_name_width)} | "
                f"{row['pending']}\n"
            )
        # Notes come last so the first pane sits on line 1 and NG jumps straight
        # to the Nth pane. parse_edit_file skips comment lines wherever they
        # appear, so this is purely about where the cursor arithmetic starts.
        file.write("\n")
        file.write('# Edit auto-switch order. Keep one pane id before "#"; edit Attribute and Pending columns.\n')
        file.write("# Reorder lines to change priority. Delete a line to remove that pane from the sequence.\n")
        file.write("# Add any AI or ordinary pane with prefix + M-a, or insert its pane id (e.g. %12) on a new line.\n")
        file.write("# A pane-id-only line preserves its existing Attribute and Pending values.\n")
        file.write("# Vim shortcut: normal-mode q saves and exits.\n")
        file.write("# Vim shortcut: normal-mode Enter saves, exits, and switches to the pane on the current line.\n")
        file.write("# Vim shortcut: normal-mode Tab / Shift-Tab jump to the next / previous non-pending pane line.\n")
        file.write("# Vim shortcut: normal-mode Alt-j / Alt-k move the current pane line down / up.\n")
        file.write("# Vim shortcut: visual-mode Alt-j / Alt-k move the whole selected block down / up.\n")
        file.write("# Vim shortcut: Alt-a / Alt-e send the current line (normal) or the selected block (visual) to the top / bottom.\n")
        file.write('# Attribute column updates @ai_agent_attribute; write "no attribute" to clear.\n')
        file.write("# Session column is the live agent display name and is informational only.\n")
        file.write('# Pending column updates @ai_agent_pending; empty clears it, "/" means no reason was provided.\n')
        file.write("# Earlier columns are informational only. Long lines intentionally do not wrap in vim.\n")
        file.write(f'# Everything below the "{NOTE_SEPARATOR}" line is a free-form note saved with this sequence.\n')
        file.write(f"{NOTE_SEPARATOR}\n")
        if note:
            file.write(note.strip("\n") + "\n")


def editor_snapshot() -> Tuple[Dict[str, Dict[str, str]], str, str]:
    # Preserve multiline values, including an empty option that prints nothing.
    boundary = "sequence-editor-" + os.urandom(16).hex()
    output = tmux_output(
        "list-panes", "-a", "-F", PANE_FORMAT, ";",
        "display-message", "-p", boundary, ";",
        "show-option", "-gqv", RANKED_OPTION, ";",
        "display-message", "-p", boundary, ";",
        "show-option", "-gqv", NOTE_OPTION,
    )
    rows, ranked, note = output.split(boundary + "\n", 2)
    return parse_panes(rows), ranked.strip(), note_with_backup(note.strip("\n"))


def prepare_editor(output_path: str, focus_target: str) -> Tuple[str, int, str]:
    """Normalize, render and locate the cursor with one pane snapshot."""
    panes, raw, note = editor_snapshot()
    ranked = normalize_sequence(raw, panes)
    if ranked != raw:
        tmux_run("set-option", "-gq", RANKED_OPTION, ranked)
    write_edit_file(ranked, output_path, note, panes)

    ordered = ranked.split()
    focus_pane = resolve_pane(focus_target, panes) if focus_target else ""
    if focus_pane in ordered:
        return ranked, ordered.index(focus_pane) + 1, focus_pane
    if focus_pane in panes:
        window = panes[focus_pane]["window_id"]
        for line, pane in enumerate(ordered, 1):
            if panes[pane]["window_id"] == window:
                return ranked, line, ""
    return ranked, 1, ""


def parse_edit_comment(comment: str, line_no: int) -> Tuple[str, str]:
    parts = comment.rsplit("|", 3)
    if len(parts) != 4:
        raise SystemExit(f"line {line_no} missing Pending, Session, or Attribute column after #: {comment}")
    _, attribute, _session_name, pending = parts
    return pending.strip(), attribute.strip()


def parse_edit_file(
    path: str, panes: Dict[str, Dict[str, str]]
) -> Tuple[List[str], Dict[str, str], Dict[str, str], str]:
    ranked: List[str] = []
    pending_reasons: Dict[str, str] = {}
    attributes: Dict[str, str] = {}
    note_lines: List[str] = []
    seen: Set[str] = set()
    in_note = False
    with open(path, encoding="utf-8") as file:
        for line_no, line in enumerate(file, start=1):
            line = line.rstrip("\n")
            if in_note:
                note_lines.append(line)
                continue
            if line.strip() == NOTE_SEPARATOR:
                in_note = True
                continue
            before_hash, hash_found, after_hash = line.partition("#")
            before_hash = before_hash.strip()
            if not before_hash:
                continue

            tokens = before_hash.split()
            if len(tokens) != 1:
                raise SystemExit(f"line {line_no} has extra text before #: {line}")

            pane = tokens[0]
            resolved = resolve_pane(pane, panes)
            if not resolved:
                raise SystemExit(f"line {line_no} pane does not resolve: {pane}")
            if resolved in seen:
                raise SystemExit(f"line {line_no} duplicate pane: {resolved}")
            if resolved not in panes:
                raise SystemExit(f"line {line_no} pane missing from current pane list: {resolved}")

            seen.add(resolved)
            ranked.append(resolved)
            if hash_found:
                pending, attribute = parse_edit_comment(after_hash, line_no)
            else:
                pending = panes[resolved]["pending"]
                attribute = panes[resolved]["attribute"]
            pending_reasons[resolved] = pending_reason(pending)
            attributes[resolved] = attribute

    return ranked, pending_reasons, attributes, "\n".join(note_lines).strip("\n")


def edit_file_cells(path: str) -> Dict[str, Tuple[str, str]]:
    """Pending and Attribute of each pane line, keyed by the pane id as written."""
    cells: Dict[str, Tuple[str, str]] = {}
    with open(path, encoding="utf-8") as file:
        for line_no, line in enumerate(file, start=1):
            line = line.rstrip("\n")
            if line.strip() == NOTE_SEPARATOR:
                break
            before_hash, hash_found, after_hash = line.partition("#")
            if before_hash.strip() and hash_found:
                pending, attribute = parse_edit_comment(after_hash, line_no)
                cells[before_hash.strip()] = (pending_reason(pending), attribute)
    return cells


def edit_file_order_and_note(path: str) -> Tuple[List[str], str]:
    """The pane ids in the order written, and the note below the separator."""
    order: List[str] = []
    note_lines: List[str] = []
    in_note = False
    with open(path, encoding="utf-8") as file:
        for line in file:
            line = line.rstrip("\n")
            if in_note:
                note_lines.append(line)
            elif line.strip() == NOTE_SEPARATOR:
                in_note = True
            elif line.partition("#")[0].strip():
                order.append(line.partition("#")[0].strip())
    return order, "\n".join(note_lines).strip("\n")


def apply_edit_file(path: str, base_path: Optional[str] = None) -> str:
    panes = load_panes()
    ranked, pending_reasons, attributes, note = parse_edit_file(path, panes)
    # The file as written when the editor opened. A cell left as it was there is
    # not the user's edit: pend_until, a release or a timeout may have changed
    # the pane while the editor was open, and writing the stale value back would
    # undo that. Only cells the user changed are applied.
    base = edit_file_cells(base_path) if base_path else {}
    # The same for the order and the note: prefix a n, a fork put first or a
    # prepend from a script may change the sequence while the editor is open.
    # Left as opened, they are not the user's edit, and the live ones stay.
    base_order, base_note = edit_file_order_and_note(base_path) if base_path else (None, None)
    if note != base_note:
        write_note(note)
    refresh_script = Path.home() / "deploy/configs/tmux/script/refresh_status_lines.sh"

    for pane in ranked:
        changed = False
        new_pending = pending_reasons[pane]
        old_pending = pending_reason(panes[pane]["pending"])
        base_pending, base_attribute = base.get(pane, (None, None))
        if new_pending != base_pending and old_pending != new_pending:
            if new_pending:
                tmux_run("set-option", "-pq", "-t", pane, "@ai_agent_pending", new_pending)
                tmux_run("set-option", "-pq", "-t", pane, "@ai_agent_running", "0")
                tmux_run("set-option", "-pqu", "-t", pane, "@ai_agent_background")
                tmux_run("set-option", "-pq", "-t", pane, "@ai_agent_unread", "0")
                tmux_run("set-option", "-pqu", "-t", pane, "@ai_agent_woke")
            else:
                tmux_run("set-option", "-pqu", "-t", pane, "@ai_agent_pending")
            changed = True

        new_attribute = attributes[pane]
        if new_attribute == "no attribute":
            new_attribute = ""

        old_attribute = panes[pane]["attribute"]
        if attributes[pane] != base_attribute and strip_tmux_format(old_attribute) != strip_tmux_format(new_attribute):
            if new_attribute:
                tmux_run("set-option", "-pq", "-t", pane, "@ai_agent_attribute", new_attribute)
            else:
                tmux_run("set-option", "-pqu", "-t", pane, "@ai_agent_attribute")
            changed = True

        if changed:
            subprocess.run([os.fspath(refresh_script), pane], check=True)

    if base_order is not None and ranked == [resolve_pane(p, panes) for p in base_order]:
        return normalize_sequence(tmux_output("show-option", "-gqv", RANKED_OPTION))
    return " ".join(ranked)


def main() -> None:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    # `required=` kwarg for add_subparsers only exists on Python 3.7+; set the
    # attribute directly so this keeps working on the host's Python 3.6.
    subparsers.required = True

    normalize_parser = subparsers.add_parser("normalize")
    normalize_parser.add_argument("ranked")

    write_parser = subparsers.add_parser("write")
    write_parser.add_argument("ranked")
    write_parser.add_argument("output")
    # Previewing a saved snapshot has to show that snapshot's note, not the
    # note of the sequence that happens to be active.
    write_parser.add_argument("--note", default=None)

    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("output")
    prepare_parser.add_argument("focus_target", nargs="?", default="")

    subparsers.add_parser("note")

    set_note_parser = subparsers.add_parser("set-note")
    set_note_parser.add_argument("note")

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("path")
    apply_parser.add_argument("--base", default=None, help="the edit file as written before the user edited it")

    encode_parser = subparsers.add_parser("encode-note")
    encode_parser.add_argument("note")

    decode_parser = subparsers.add_parser("decode-note")
    decode_parser.add_argument("encoded")

    args = parser.parse_args()
    if args.command == "normalize":
        print(normalize_sequence(args.ranked), end="")
    elif args.command == "write":
        note = active_note() if args.note is None else args.note
        write_edit_file(args.ranked, args.output, note)
    elif args.command == "prepare":
        ranked, line, focus_pane = prepare_editor(args.output, args.focus_target)
        print(ranked, line, focus_pane, sep="\n")
    elif args.command == "note":
        print(active_note(), end="")
    elif args.command == "set-note":
        write_note(args.note)
    elif args.command == "apply":
        print(apply_edit_file(args.path, args.base), end="")
    elif args.command == "encode-note":
        print(encode_note(args.note), end="")
    elif args.command == "decode-note":
        print(decode_note(args.encoded), end="")
    else:
        raise SystemExit(f"unknown command: {args.command}")


if __name__ == "__main__":
    main()
