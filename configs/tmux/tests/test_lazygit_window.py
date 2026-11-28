"""Tests for ensure_lazygit_window.sh (prefix k L)."""

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest


TMUX_DIR = Path(__file__).resolve().parents[1]
SCRIPT = TMUX_DIR / "script/ensure_lazygit_window.sh"


class EnsureLazygitWindowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tma-lazygit-test-", dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.socket = self.root / "socket"

        self.repo_a = self.root / "repo-a"
        self.repo_a_sub = self.repo_a / "nested/dir"
        self.repo_a_sub.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo_a)], check=True)

        self.repo_b = self.root / "repo-b"
        self.repo_b.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo_b)], check=True)

        self.non_repo = self.root / "not-a-repo"
        self.non_repo.mkdir(parents=True)

        self.fake_lazygit = self.root / "lazygit"
        self.fake_lazygit.symlink_to(sys.executable)
        self.launch_cmd = f"exec {shlex.quote(str(self.fake_lazygit))} -c 'import time; time.sleep(600)'"

        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "work", "-c", str(self.repo_a), "sleep 600")
        self.addCleanup(self._kill_server)

    def _kill_server(self):
        subprocess.run(["tmux", "-S", str(self.socket), "kill-server"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def tmux(self, *args):
        return subprocess.check_output(
            ["tmux", "-S", str(self.socket), *args], text=True
        ).strip()

    def active_window_id(self, session="work"):
        lines = self.tmux(
            "list-windows", "-t", f"={session}", "-F", "#{window_active}\t#{window_id}"
        ).splitlines()
        for line in lines:
            active, win_id = line.split("\t")
            if active == "1":
                return win_id
        self.fail(f"no active window in session {session}")

    def run_script(self, session, workdir, check=True):
        env = dict(os.environ)
        env["TMUX"] = f"{self.socket},0,0"
        env.pop("TMUX_PANE", None)
        env["LAZYGIT_CMD"] = self.launch_cmd
        env["LAZYGIT_PROCESS_NAME"] = "lazygit"
        return subprocess.run(
            [str(SCRIPT), session, str(workdir)],
            env=env,
            text=True,
            capture_output=True,
            check=check,
        )

    def wait_pane_cmd(self, pane_id, expected="lazygit"):
        deadline = time.monotonic() + 5
        last_cmd = ""
        while time.monotonic() < deadline:
            last_cmd = self.tmux("display-message", "-p", "-t", pane_id, "#{pane_current_command}")
            if last_cmd == expected:
                return
            time.sleep(0.05)
        self.fail(f"pane {pane_id} command did not become {expected!r} (got {last_cmd!r})")

    def test_creates_reuses_same_repo_and_respawns_for_new_repo(self):
        self.run_script("work", self.repo_a_sub)

        windows = self.tmux("list-windows", "-t", "=work", "-F", "#{window_id}\t#{window_name}\t#{@lazygit_window}\t#{@lazygit_path}").splitlines()
        self.assertEqual(len(windows), 2)
        lg_win_id, lg_name, lg_tag, lg_path = windows[1].split("\t")
        self.assertEqual(lg_name, "lazygit")
        self.assertEqual(lg_tag, "1")
        self.assertEqual(lg_path, str(self.repo_a.resolve()))

        self.assertEqual(self.active_window_id("work"), lg_win_id)
        lg_pane = self.tmux("display-message", "-p", "-t", lg_win_id, "#{pane_id}")
        self.wait_pane_cmd(lg_pane)
        pid_a = self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_pid}")

        # Switch away and invoke again from repo_a root: should reuse without respawning.
        first_win = windows[0].split("\t")[0]
        self.tmux("select-window", "-t", first_win)
        self.run_script("work", self.repo_a)

        self.assertEqual(self.active_window_id("work"), lg_win_id)
        self.assertEqual(len(self.tmux("list-windows", "-t", "=work").splitlines()), 2)
        self.assertEqual(self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_pid}"), pid_a)

        # Invoke from repo_b: should reuse the same window, respawn in repo_b.
        self.tmux("select-window", "-t", first_win)
        self.run_script("work", self.repo_b)

        self.assertEqual(self.active_window_id("work"), lg_win_id)
        self.assertEqual(len(self.tmux("list-windows", "-t", "=work").splitlines()), 2)
        self.wait_pane_cmd(lg_pane)
        self.assertNotEqual(self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_pid}"), pid_a)
        self.assertEqual(
            self.tmux("display-message", "-p", "-t", lg_win_id, "#{@lazygit_path}"),
            str(self.repo_b.resolve()),
        )
        self.assertEqual(
            self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_current_path}"),
            str(self.repo_b.resolve()),
        )

    def test_adopts_existing_untagged_lazygit_window(self):
        manual_win = self.tmux(
            "new-window", "-d", "-P", "-F", "#{window_id}",
            "-t", "=work:", "-n", "deploy", "-c", str(self.repo_a), self.launch_cmd,
        )
        manual_pane = self.tmux("display-message", "-p", "-t", manual_win, "#{pane_id}")
        self.wait_pane_cmd(manual_pane)
        pid_before = self.tmux("display-message", "-p", "-t", manual_pane, "#{pane_pid}")

        # Same repo: adopts and switches without respawning.
        self.run_script("work", self.repo_a_sub)
        self.assertEqual(self.active_window_id("work"), manual_win)
        self.assertEqual(len(self.tmux("list-windows", "-t", "=work").splitlines()), 2)
        self.assertEqual(self.tmux("display-message", "-p", "-t", manual_pane, "#{pane_pid}"), pid_before)
        self.assertEqual(self.tmux("display-message", "-p", "-t", manual_win, "#{@lazygit_window}"), "1")

        # Different repo: reuses adopted window and respawns in repo_b.
        self.run_script("work", self.repo_b)
        self.assertEqual(self.active_window_id("work"), manual_win)
        self.wait_pane_cmd(manual_pane)
        self.assertNotEqual(self.tmux("display-message", "-p", "-t", manual_pane, "#{pane_pid}"), pid_before)
        self.assertEqual(
            self.tmux("display-message", "-p", "-t", manual_pane, "#{pane_current_path}"),
            str(self.repo_b.resolve()),
        )

    def test_non_git_directory_fails_without_touching_existing_window(self):
        self.run_script("work", self.repo_a)
        lg_win = self.active_window_id("work")
        lg_pane = self.tmux("display-message", "-p", "-t", lg_win, "#{pane_id}")
        self.wait_pane_cmd(lg_pane)
        pid_before = self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_pid}")

        result = self.run_script("work", self.non_repo, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.tmux("display-message", "-p", "-t", lg_pane, "#{pane_pid}"), pid_before)
        self.assertEqual(
            self.tmux("display-message", "-p", "-t", lg_win, "#{@lazygit_path}"),
            str(self.repo_a.resolve()),
        )


if __name__ == "__main__":
    unittest.main()
