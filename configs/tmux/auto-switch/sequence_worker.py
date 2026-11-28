"""Keep the sequence editor's prepare and apply commands warm for one tmux server."""

import fcntl
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

from sequence_edit import RANKED_OPTION, apply_edit_file, prepare_editor, tmux_run
import session_names  # Preload the resolver before accepting requests.


REQUEST_TIMEOUT = 3


def stop_previous(path: Path) -> None:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(REQUEST_TIMEOUT)
        try:
            client.connect(str(path))
        except FileNotFoundError:
            return
        except ConnectionRefusedError:
            path.unlink(missing_ok=True)
            return
        client.sendall(b"stop\n")
        with client.makefile("rb") as response:
            if response.readline() != b"ok\n":
                raise RuntimeError(f"could not stop the sequence editor worker at {path}")


def prepare(request) -> bytes:
    output = os.fsdecode(request.readline(4096).rstrip(b"\n"))
    focus = os.fsdecode(request.readline(4096).rstrip(b"\n"))
    if not output:
        return b"missing output path\n"
    try:
        ranked, line, pane = prepare_editor(output, focus)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError, SystemExit) as error:
        return (str(error).replace("\n", " ") + "\n").encode()
    return f"ok\n{ranked}\n{line}\n{pane}\n".encode()


def apply(request) -> bytes:
    edited = os.fsdecode(request.readline(4096).rstrip(b"\n"))
    base = os.fsdecode(request.readline(4096).rstrip(b"\n"))
    if not edited:
        return b"missing edited path\n"
    try:
        ranked = apply_edit_file(edited, base or None)
        tmux_run("set-option", "-gq", RANKED_OPTION, ranked)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError, SystemExit) as error:
        return (str(error).replace("\n", " ") + "\n").encode()
    return f"ok\n{ranked}\n".encode()


def serve(listener: socket.socket, path: Path) -> None:
    while True:
        connection, _ = listener.accept()
        with connection:
            connection.settimeout(REQUEST_TIMEOUT)
            try:
                with connection.makefile("rb") as request:
                    command = request.readline(32)
                    if command == b"stop\n":
                        listener.close()
                        path.unlink()
                        connection.sendall(b"ok\n")
                        return
                    if command == b"prepare\n":
                        response = prepare(request)
                    elif command == b"apply\n":
                        response = apply(request)
                    else:
                        response = b"invalid request\n"
                    connection.sendall(response)
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                if listener.fileno() == -1:
                    return
                # A client can close or abandon a request without stopping us.


def run(tmux_socket: str, path: Path) -> None:
    os.environ["TMUX"] = f"{tmux_socket},0,0"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError(f"sequence editor runtime directory is not private: {path.parent}")

        with socket.socket(socket.AF_UNIX) as listener:
            # Serialize config reloads, and wait for the old worker to release
            # its socket before binding the replacement.
            fcntl.flock(directory, fcntl.LOCK_EX)
            stop_previous(path)
            listener.bind(str(path))
            try:
                listener.listen()
                fcntl.flock(directory, fcntl.LOCK_UN)
                serve(listener, path)
            finally:
                if listener.fileno() != -1:
                    path.unlink(missing_ok=True)
    finally:
        os.close(directory)


def stop_on_signal(_signal, _frame) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, stop_on_signal)
    try:
        run(sys.argv[1], Path(sys.argv[2]))
    except KeyboardInterrupt:
        pass
