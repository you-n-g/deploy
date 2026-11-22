"""Exercise the actual paste shortcut with and without a desktop clipboard."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


TMUX_DIR = Path(__file__).resolve().parents[1]


class ClipboardTest(unittest.TestCase):
    def tmux(self, *args):
        return subprocess.check_output([*self.command, *args], env=self.env, text=True)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        self.fail("tmux did not reach the expected state")

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="tmux-clipboard-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.received = self.root / "received"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for command in ("mktemp", "rm", "tmux"):
            (self.bin / command).symlink_to(shutil.which(command))

        self.env = dict(os.environ, HOME=temp.name, TERM="xterm-256color")
        for name in ("TMUX", "TMUX_PANE", "DISPLAY", "WAYLAND_DISPLAY"):
            self.env.pop(name, None)
        (self.root / "deploy").symlink_to(TMUX_DIR.parents[1], target_is_directory=True)
        self.command = ["tmux", "-S", str(self.root / "socket")]
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "test",
                  'stty raw -echo; printf "copied in tmux\\r\\n\\033[?2004h"; cat > "$HOME/received"')
        self.addCleanup(self.tmux, "kill-server")
        self.tmux("set-option", "-w", "mode-keys", "vi")
        self.tmux("source-file", str(TMUX_DIR / "clipboard.conf"))
        self.tmux("set-environment", "-t", "test", "PATH", str(self.bin))
        self.wait_for(self.received.exists)

        client = subprocess.Popen([*self.command, "-C", "attach", "-t", "test"],
                                  env=self.env, stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(client.communicate, timeout=5)
        self.wait_for(lambda: self.tmux("list-clients", "-F", "#{client_name}").strip())
        self.client = self.tmux("list-clients", "-F", "#{client_name}").strip()

    def paste(self):
        self.tmux("send-keys", "-K", "-c", self.client, "C-b", "]")

    def assert_pasted(self, data):
        expected = b"\x1b[200~" + data + b"\x1b[201~"
        self.wait_for(lambda: self.received.stat().st_size >= len(expected))
        self.assertEqual(self.received.read_bytes(), expected)

    def test_headless_paste_uses_tmux_buffer(self):
        self.tmux("set-environment", "-t", "test", "TEST_SECRET", "never-paste-this")
        self.tmux("send-keys", "-K", "-c", self.client, "C-b", "[", "g", "0", "Space", "$", "y")
        self.assertEqual(self.tmux("show-buffer"), "copied in tmux")
        self.paste()
        self.assert_pasted(b"copied in tmux")
        self.assertEqual(self.tmux("list-panes", "-F", "#{pane_in_mode}").strip(), "0")

    def test_paste_uses_the_session_display_and_preserves_trailing_newline(self):
        xsel = self.bin / "xsel"
        xsel.write_text('#!/bin/sh\n[ "$DISPLAY" = :19 ] || exit 1\nprintf "desktop\\n"\n')
        xsel.chmod(0o755)
        self.tmux("set-environment", "-t", "test", "DISPLAY", ":19")
        self.tmux("set-buffer", "copied in tmux")
        self.paste()
        self.assert_pasted(b"desktop\r")
