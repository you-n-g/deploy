"""Exercise the prefix help menu with a page larger than tmux's argv limit."""

import fcntl
import os
from pathlib import Path
import pty
import select
import shlex
import shutil
import struct
import subprocess
import tempfile
import termios
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "script/help_menu.py"


class HelpMenuTest(unittest.TestCase):
    def test_large_page_opens_and_its_bindings_run(self):
        with tempfile.TemporaryDirectory(prefix="tma-help-test-", dir="/tmp") as directory:
            root = Path(directory)
            script = root / "script/help_menu.py"
            script.parent.mkdir()
            shutil.copy2(SCRIPT, script)
            (root / "jump-history.conf").touch()
            (root / "tmux.conf").write_text("\n".join([
                shlex.join(["bind", "-T", "prefix", "H", "run-shell", f"{script} #{{q:client_name}}"]),
                *(shlex.join(["bind", "-N", f"Action {key}", "-T", "prefix", f"M-{key}",
                              "set-option", "-g", "@help-selected", self.value(key)])
                  for key in "abcdefghijklmnopqrstuvwxyz"),
            ]) + "\n")
            command = ["tmux", "-S", str(root / "socket")]

            def tmux(*args):
                return subprocess.check_output([*command, *args], text=True).strip()

            tmux("-f", str(root / "tmux.conf"), "new-session", "-d", "-s", "test", "sleep 600")
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
            env = dict(os.environ, TERM="xterm-256color")
            env.pop("TMUX", None)
            client = subprocess.Popen([*command, "attach-session", "-t", "test"],
                                      stdin=slave, stdout=slave, stderr=slave, env=env)
            os.close(slave)
            try:
                deadline = time.monotonic() + 5
                while not (target := tmux("list-clients", "-F", "#{client_name}")):
                    self.assertLess(time.monotonic(), deadline, "tmux client did not attach")
                    time.sleep(0.02)

                tmux("send-keys", "-K", "-c", target, "C-b", "H")
                self.wait_output(master, "快捷键 1/2")
                tmux("send-keys", "-K", "-c", target, "NPage")
                self.wait_output(master, "Action z")
                tmux("send-keys", "-K", "-c", target, "M-z")
                deadline = time.monotonic() + 5
                while not (selected := tmux("show-option", "-gqv", "@help-selected")):
                    self.assertLess(time.monotonic(), deadline, "menu action did not run")
                    time.sleep(0.02)
                self.assertEqual(selected, self.value("z"))
            finally:
                tmux("kill-server")
                client.wait(timeout=5)
                os.close(master)

    @staticmethod
    def value(key):
        return f"{key} 'quoted' #tag $HOME \\ " + "x" * 1400

    def wait_output(self, master, text):
        output = b""
        deadline = time.monotonic() + 5
        while text.encode() not in output:
            self.assertLess(time.monotonic(), deadline, f"{text!r} not shown")
            if select.select([master], [], [], 0.05)[0]:
                output += os.read(master, 65536)
