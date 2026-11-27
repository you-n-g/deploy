"""Exercise the switch entry point on a separate tmux server."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shlex
import shutil
import struct
import subprocess
import sys
import termios
import tempfile
import time
import unittest


AI = Path(__file__).resolve().parents[1] / "ai"
TOOLS = ("tmux", "zsh", "zstd", "flock")

AGENT = '''
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import uuid

backend = Path(sys.argv[0]).name
ctypes.CDLL(None).prctl(15, backend.encode(), 0, 0, 0)
args = sys.argv[1:]
resuming = "resume" in args or "--resume" in args
session = args[-1] if resuming else str(uuid.uuid4())
root = Path(os.environ["XDG_STATE_HOME"])
text = args[-1] if args and not resuming else "Fixture question " + backend
answer = "Fixture answer " + backend

if backend == "codex":
    home = Path(os.environ["CODEX_HOME"])
    directory = home / "sessions"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"rollout-2026-11-22T00-00-00-{session}.jsonl"
    rows = [{"type": "response_item", "payload": {"type": "message", "role": role,
             "content": [{"type": "input_text", "text": content}]}}
            for role, content in (("user", text), ("assistant", answer))]
    if not path.exists():
        path.write_text("".join(json.dumps(row) + "\\n" for row in rows))
    with (home / "session_index.jsonl").open("a") as index:
        index.write(json.dumps({"id": session, "thread_name": "Codex task"}) + "\\n")
    handle = path.open()
else:
    directory = Path(os.environ["DSH_HOME"]) / "sessions" / "fixture" / session
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "session.v4.jsonl.zstd"
    rows = [
        {"type": "session", "id": session},
        {"type": "user/message", "data": {"source": {"kind": "runtime-context"},
         "content": [{"type": "text", "text": "harness-only instruction"}]}},
        {"type": "user/message", "data": {"source": {"kind": "user"},
         "content": [{"type": "text", "text": text}]}},
        {"type": "assistant/message", "data": {"message":
         {"content": [{"type": "text", "text": answer}]}}},
    ]
    if not path.exists():
        raw = "".join(json.dumps(row) + "\\n" for row in rows).encode()
        with path.open("wb") as out:
            subprocess.run(["zstd", "-q", "-c"], input=raw, stdout=out, check=True)
    handle = (directory / "session.lock").open("a")

(root / (backend + ".json")).write_text(json.dumps({"session": session, "args": args}))
while True:
    signal.pause()
'''


@unittest.skipUnless(sys.platform == "linux" and all(map(shutil.which, TOOLS)), "Linux tmux integration")
class BackendSwitchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="tma-switch-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.socket = self.root / "socket"
        self.doc = self.root / "handoff.md"
        self.state = self.root / "state"
        self.state.mkdir()
        self.env = dict(
            os.environ, TMUX=f"{self.socket},0,0", TMUX_PANE="",
            ZDOTDIR=str(self.root), CODEX_HOME=str(self.root / "codex-home"),
            DSH_HOME=str(self.root / "dsh-home"), XDG_STATE_HOME=str(self.state),
            TMA_HANDOFF_DOC=str(self.doc), AI_AGENT_STATE_LOG=str(self.root / "state.log"),
            PATH=str(self.root) + os.pathsep + os.environ["PATH"],
        )
        (self.root / ".zshrc").write_text("codexr() { codex \"$@\"; }\n")
        for cli in ("codex", "dsh-tui"):
            path = self.root / cli
            path.write_text(f"#!{sys.executable}\n{AGENT}")
            path.chmod(0o755)
        (self.root / "dsh").symlink_to(self.root / "dsh-tui")
        subprocess.run([sys.executable, str(AI / "tma_handoff.py"), "init", str(self.doc)], check=True)
        self.pane = self.tmux(
            "-f", "/dev/null", "new-session", "-d", "-s", "test", "-n", "review",
            "-P", "-F", "#{pane_id}", "-c", str(self.root),
            "exec " + shlex.quote(str(self.root / "codex")),
        )
        self.addCleanup(lambda: subprocess.run(
            ["tmux", "-S", str(self.socket), "kill-server"], stderr=subprocess.DEVNULL,
        ))
        self.origin = self.launch("codex")["session"]

    def tmux(self, *args):
        return subprocess.check_output(
            ["tmux", "-S", str(self.socket), *args], env=self.env, text=True,
        ).strip()

    def launch(self, cli):
        status = self.state / (cli + ".json")
        deadline = time.monotonic() + 4
        while not status.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        return json.loads(status.read_text())

    def switch(self, *args):
        return subprocess.run(
            [str(AI / "switch_backend.sh"), *args], env=self.env,
            capture_output=True, text=True, timeout=20,
        )

    def test_round_trip_keeps_the_same_pane_title_and_handoff_chain(self):
        sibling = self.tmux("split-window", "-h", "-d", "-t", self.pane, "-P", "-F", "#{pane_id}", "sleep 60")
        initial = self.tmux("display-message", "-p", "-t", self.pane, "#{window_name}|#{pane_current_path}")
        switched = self.switch("--apply", self.pane, "dsh")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        first = self.launch("dsh-tui")
        self.assertEqual(first["args"][0], "--")
        first_doc = Path(first["args"][-1].split('"')[1])
        self.assertEqual(first_doc.stat().st_mode & 0o777, 0o600)
        self.assertIn("Fixture answer codex", first_doc.read_text())
        self.assertIn(str(first_doc), first["args"][-1])

        switched = self.switch("--apply", self.pane, "codex")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        last = self.launch("codex")
        second_doc = Path(last["args"][-1].split('"')[1])
        self.assertIn(str(first_doc), second_doc.read_text())
        self.assertIn("Fixture answer dsh-tui", second_doc.read_text())
        self.assertNotIn("harness-only instruction", second_doc.read_text())
        self.assertEqual(self.tmux("display-message", "-p", "-t", self.pane, "#{window_name}|#{pane_current_path}"), initial)
        self.assertEqual(self.tmux("display-message", "-p", "-t", sibling, "#{pane_id}"), sibling)
        handoff = self.doc.read_text()
        for value in (self.origin, first["session"], last["session"], "Codex task"):
            self.assertIn(value, handoff)
        restored = self.switch("--apply", "--resume", first["session"], self.pane, "dsh")
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(self.launch("dsh-tui")["session"], first["session"])
        switched = self.switch("--apply", self.pane, "codex")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        restored_doc = Path(self.launch("codex")["args"][-1].split('"')[1])
        self.assertIn(str(first_doc), restored_doc.read_text())

    def test_busy_and_invalid_handoff_leave_the_source_process_running(self):
        pid = self.tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}")
        self.tmux("set-option", "-p", "-t", self.pane, "@ai_agent_running", "1")
        self.assertEqual(self.switch("--apply", self.pane, "dsh").returncode, 3)
        self.tmux("set-option", "-p", "-t", self.pane, "@ai_agent_running", "0")
        self.doc.write_text("Missing generated blocks\n")
        invalid = self.switch("--apply", self.pane, "dsh")
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("TMA-SWITCHES:BEGIN/END pair", invalid.stderr)
        self.assertEqual(self.tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}"), pid)

    def test_default_ledger_migrates_the_old_filename_and_keeps_existing_rows(self):
        handoffs = self.root / "farside/llm/skills/tma-backend-switch/handoffs"
        handoffs.mkdir(parents=True)
        legacy = self.doc.rename(handoffs / "tma-backend-codex-to-dsh.md")
        ledger = handoffs / "tma-backend-switch.md"
        subprocess.run(
            [sys.executable, str(AI / "tma_handoff.py"), "append", str(legacy), "| previous switch |"],
            check=True,
        )
        self.env["HOME"] = str(self.root)
        del self.env["TMA_HANDOFF_DOC"]

        preview = self.switch(self.pane, "dsh")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn(str(ledger), preview.stdout)
        self.assertFalse(ledger.exists())

        switched = self.switch("--apply", self.pane, "dsh")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        self.assertTrue(legacy.is_symlink())
        self.assertEqual(legacy.resolve(), ledger)
        self.assertIn("| previous switch |", ledger.read_text())
        self.assertIn(self.origin, ledger.read_text())

    def test_status_menu_can_switch_the_current_pane(self):
        config = (AI.parent / "tmux.conf").read_text()
        begin = config.index("bind -N '菜单：更新 pane 状态")
        end = config.index("\n\n", begin)
        menu = self.root / "menu.conf"
        menu.write_text(config[begin:end].replace("~/deploy/configs/tmux/ai", str(AI)) + "\n")
        self.tmux("source-file", str(menu))

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 140, 0, 0))
        env = dict(self.env, TERM="xterm-256color")
        with subprocess.Popen(
            ["tmux", "-S", str(self.socket), "attach-session", "-t", "test"],
            env=env, stdin=slave, stdout=slave, stderr=slave,
        ) as client:
            os.close(slave)

            def expect(text):
                output = b""
                deadline = time.monotonic() + 5
                while text.encode() not in output and time.monotonic() < deadline:
                    if select.select([master], [], [], 0.1)[0]:
                        output += os.read(master, 64 * 1024)
                self.assertIn(text.encode(), output)

            try:
                expect("review")
                os.write(master, b"\x02u")
                expect("切换后端")
                os.write(master, b"b")
                expect("切换 TMA 后端")
                dispatch = ["bash", str(AI.parent / "wrapper/dispatch.sh")]
                backends = subprocess.check_output([*dispatch, "--list"], env=self.env, text=True)
                installed = [
                    backend for backend in backends.splitlines() if backend != "codex"
                    and subprocess.run([*dispatch, backend, "installed"], env=self.env).returncode == 0
                ]
                os.write(master, str(installed.index("dsh") + 1).encode())
                self.assertIn("TMA handoff", self.launch("dsh-tui")["args"][-1])
            finally:
                client.terminate()
                os.close(master)


if __name__ == "__main__":
    unittest.main()
