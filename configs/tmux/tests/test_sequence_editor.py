"""Sequence preparation against a private tmux server, including edit races."""

import os
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest


TMUX_DIR = Path(__file__).resolve().parents[1]


class SequenceEditorTest(unittest.TestCase):
    def tmux(self, *args):
        return subprocess.check_output(
            [self.tmux_bin, "-S", self.socket, *args], universal_newlines=True).strip()

    def helper(self, *args):
        return subprocess.check_output(
            [sys.executable, str(TMUX_DIR / "auto-switch/sequence_edit.py"), *args],
            env=self.env, universal_newlines=True)

    def wait_until(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        self.fail("timed out waiting for the sequence editor")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tma-sequence-editor-", dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.socket = str(self.root / "socket")
        self.tmux_bin = shutil.which("tmux")
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "test", "sleep 600")
        self.addCleanup(lambda: subprocess.run(
            [self.tmux_bin, "-S", self.socket, "kill-server"], stderr=subprocess.DEVNULL))
        self.first = self.tmux("display-message", "-p", "-t", "test:", "#{pane_id}")
        self.second = self.tmux("new-window", "-d", "-P", "-F", "#{pane_id}",
                                "-t", "test:", "-n", "ordinary", "sleep 600")
        self.ranked = self.first + " " + self.second
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", self.ranked)
        self.env = dict(os.environ, TMUX=self.socket + ",0,0", TMUX_PANE=self.first,
                        XDG_STATE_HOME=str(self.root / "state"))
        self.output = self.root / "sequence"

    def test_prepare_normalizes_and_preserves_content_and_focus(self):
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes",
                  self.second + " " + self.first + " " + self.second)
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes_note", "备注\n# keep this")
        self.tmux("set-option", "-pq", "-t", self.first, "@ai_agent_attribute", "正在处理")
        self.tmux("set-option", "-pq", "-t", self.first, "@ai_agent_pending", "等结果")
        self.tmux("set-option", "-pq", "-t", self.second, "@ai_agent_unread", "1")
        prepared = self.helper("prepare", str(self.output), self.first).splitlines()
        normalized = self.second + " " + self.first
        self.assertEqual(prepared, [normalized, "2", self.first])
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes"), normalized)
        content = self.output.read_text()
        for text in ["正在处理", "等结果", "unread", "ordinary", "备注\n# keep this"]:
            self.assertIn(text, content)
        reference = self.root / "reference"
        self.helper("write", normalized, str(reference))
        self.assertEqual(content, reference.read_text())

    def test_prepare_renders_sanitized_live_session_name(self):
        codex = self.root / "codex"
        codex.symlink_to(shutil.which("bash"))
        pane = self.tmux("new-window", "-d", "-P", "-F", "#{pane_id}",
                         "-t", "test:", str(codex), "-c", "read -r")
        self.tmux("set-option", "-pq", "-t", pane, "@tma_switch_name", "live\t| name")
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", pane)

        self.helper("prepare", str(self.output), pane)

        first_row = self.output.read_text().splitlines()[0]
        self.assertIn("| live ¦ name |", first_row)

    def test_focus_uses_ranked_sibling_when_current_pane_is_not_in_sequence(self):
        sibling = self.tmux("split-window", "-d", "-P", "-F", "#{pane_id}",
                           "-t", self.second, "sleep 600")
        self.assertEqual(self.helper("prepare", str(self.output), sibling),
                         self.ranked + "\n2\n\n")

    def test_empty_sequence_opens_at_first_line_and_keeps_note(self):
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", "")
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes_note", "empty list note")
        self.assertEqual(self.helper("prepare", str(self.output)), "\n1\n\n")
        self.assertIn("empty list note", self.output.read_text())

    def test_unchanged_edit_preserves_updates_that_arrive_while_editor_is_open(self):
        self.helper("prepare", str(self.output), self.first)
        baseline = self.root / "baseline"
        baseline.write_text(self.output.read_text())
        changed_order = self.second + " " + self.first
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", changed_order)
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes_note", "new note")
        self.tmux("set-option", "-pq", "-t", self.first, "@ai_agent_pending", "new wait")
        result = self.helper("apply", str(self.output), "--base", str(baseline))
        self.assertEqual(result, changed_order)
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes_note"), "new note")
        self.assertEqual(self.tmux("show-option", "-pqv", "-t", self.first, "@ai_agent_pending"), "new wait")

    @unittest.skipUnless(shutil.which("vim") and shutil.which("zsh") and hasattr(socket, "SO_PEERCRED"),
                         "requires Vim, zsh and Unix socket peer credentials")
    def test_native_editor_uses_live_worker_and_replaces_it_on_reload(self):
        self.tmux("set-environment", "-g", "SEQUENCE_EDIT_PYTHON", sys.executable)
        self.tmux("set-environment", "-g", "VISUAL", shutil.which("vim"))
        self.tmux("set-environment", "-g", "XDG_STATE_HOME", str(self.root / "state"))
        self.tmux("resize-window", "-t", self.first, "-x", "120", "-y", "40")
        self.tmux("split-window", "-d", "-t", self.first, "sleep 600")
        self.tmux("resize-pane", "-Z", "-t", self.first)
        server_pid = self.tmux("display-message", "-p", "#{pid}")
        worker_socket = Path(f"/tmp/tma-sequence-editor-{os.getuid()}/{server_pid}.sock")

        def worker_pid():
            with socket.socket(socket.AF_UNIX) as client:
                try:
                    client.connect(str(worker_socket))
                except (FileNotFoundError, ConnectionRefusedError):
                    return None
                credentials = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                return struct.unpack("3i", credentials)[0]

        def floating():
            return self.tmux("list-panes", "-t", self.first, "-f", "#{pane_floating_flag}", "-F", "#{pane_id}")

        def open_and_check(note, paused_worker=None):
            self.tmux("set-option", "-g", "@auto_switch_ranked_panes_note", note)
            if paused_worker:
                os.kill(paused_worker, signal.SIGSTOP)
            try:
                self.tmux("run-shell", "-t", self.first, "-C", "#{@tma-sequence-editor}")
                pane = floating()
                self.assertTrue(pane)
                if paused_worker:
                    self.wait_until(lambda: "Opening sequence editor..." in
                                    self.tmux("capture-pane", "-p", "-t", pane))
            finally:
                if paused_worker:
                    os.kill(paused_worker, signal.SIGCONT)
            self.wait_until(lambda: note in self.tmux("capture-pane", "-p", "-t", pane))
            self.assertEqual(
                self.tmux("display-message", "-p", "-t", pane,
                          "#{window_zoomed_flag} #{@jump-history-skip} #{@status_anchor_pane}"),
                f"0 1 {self.first}",
            )
            self.tmux("send-keys", "-t", pane, "q")
            self.wait_until(lambda: not floating())

        editor_conf = self.root / "editor.conf"
        config = (TMUX_DIR / "auto-switch/sequence_editor.conf").read_text()
        editor_conf.write_text(config.replace("~/deploy/configs/tmux", str(TMUX_DIR)))
        self.tmux("source-file", str(TMUX_DIR / "script/new_float_pane.conf"))
        self.tmux("source-file", str(editor_conf))
        self.wait_until(worker_pid)
        original_pid = worker_pid()
        open_and_check("first live note", paused_worker=original_pid)
        open_and_check("second live note")
        self.assertEqual(worker_pid(), original_pid)

        # Unchanged exit must skip overwriting concurrent live updates.
        self.tmux("run-shell", "-t", self.first, "-C", "#{@tma-sequence-editor}")
        pane = floating()
        self.wait_until(lambda: "second live note" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", self.second + " " + self.first)
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes_note", "concurrent note")
        self.tmux("send-keys", "-t", pane, "q")
        self.wait_until(lambda: not floating())
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes"),
                         self.second + " " + self.first)
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes_note"),
                         "concurrent note")

        # Edited exit applies through the warm worker and updates order + note.
        self.tmux("run-shell", "-t", self.first, "-C", "#{@tma-sequence-editor}")
        pane = floating()
        self.wait_until(lambda: "concurrent note" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("send-keys", "-t", pane, "gg", "dd", "p", "G", "cc", "edited via worker", "Escape", "q")
        self.wait_until(lambda: not floating())
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes"),
                         self.first + " " + self.second)
        self.assertEqual(self.tmux("show-option", "-gqv", "@auto_switch_ranked_panes_note"),
                         "edited via worker")
        self.assertEqual(worker_pid(), original_pid)

        # Pressing Enter jumps to the selected pane row without an edit.
        self.tmux("run-shell", "-t", self.first, "-C", "#{@tma-sequence-editor}")
        pane = floating()
        self.wait_until(lambda: "edited via worker" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("send-keys", "-t", pane, "j", "Enter")
        self.wait_until(lambda: not floating())
        self.assertEqual(self.tmux("display-message", "-p", "-t", "test:", "#{pane_id}"), self.second)
        self.tmux("select-window", "-t", self.first)

        self.tmux("source-file", str(editor_conf))
        self.wait_until(lambda: worker_pid() not in (None, original_pid))
        open_and_check("note after reload")
        self.tmux("kill-server")
        self.wait_until(lambda: not worker_socket.exists())


if __name__ == "__main__":
    unittest.main()
