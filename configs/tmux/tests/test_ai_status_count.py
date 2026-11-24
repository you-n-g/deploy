"""Status-bar AI counts and the auto-switch activity moon."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


TMUX_DIR = Path(__file__).resolve().parents[1]
PRINT_STATUS = str(TMUX_DIR / "script/print_ai_status.sh")
PRINT_SUMMARY = str(TMUX_DIR / "script/print_ai_window_summary.sh")
PRINT_MOON = str(TMUX_DIR / "auto-switch/print-activity-moon.py")


class AiStatusCountTest(unittest.TestCase):
    def tmux(self, *args):
        return subprocess.check_output(
            [self.tmux_bin, "-S", self.socket, *args], universal_newlines=True
        ).strip()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tmux-ai-status-test-", dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.socket = str(Path(self.temp.name) / "socket")
        self.tmux_bin = shutil.which("tmux")
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "work", "sleep 600")
        self.addCleanup(lambda: subprocess.run(
            [self.tmux_bin, "-S", self.socket, "kill-server"], stderr=subprocess.DEVNULL
        ))
        self.env = dict(os.environ, TMUX=self.socket + ",0,0")

    def status(self):
        return subprocess.check_output(["bash", PRINT_STATUS], env=self.env, universal_newlines=True).strip()

    def make_unread_window(self, name, tma_created=None):
        pane = self.tmux("new-window", "-t", "work:", "-n", name, "-P", "-F", "#{pane_id}", "sleep 600")
        self.tmux("set-option", "-pq", "-t", pane, "@ai_agent_running", "0")
        self.tmux("set-option", "-pq", "-t", pane, "@ai_agent_unread", "1")
        self.tmux("set-option", "-pq", "-t", pane, "@ai_agent_attribute", name)
        if tma_created is not None:
            self.tmux("set-option", "-wq", "-t", pane, "@tma_created", str(tma_created))
        return pane

    def test_restored_zero_tma_created_still_counts_as_user_unread(self):
        p_unset = self.make_unread_window("user-unset", tma_created=None)
        p_zero = self.make_unread_window("user-restored-zero", tma_created=0)
        p_agent = self.make_unread_window("agent-child", tma_created=1)

        # Default @status_count_tma_unread=off: both user windows count (!2), agent window does not.
        self.assertEqual(self.status(), "!2")

        # Ranking one of the two unread user windows turns the count mixed-orange; ranking both turns it red.
        self.tmux("set-option", "-gq", "@auto_switch_ranked_panes", p_zero)
        self.assertEqual(self.status(), "#[fg=colour214]!2#[fg=cyan]")
        self.tmux("set-option", "-gq", "@auto_switch_ranked_panes", p_unset + " " + p_zero)
        self.assertEqual(self.status(), "#[fg=colour196]!2#[fg=cyan]")

        # Enabling @status_count_tma_unread includes the @tma_created=1 window as well (!3).
        self.tmux("set-option", "-gq", "@status_count_tma_unread", "on")
        self.assertEqual(self.status(), "#[fg=colour214]!3#[fg=cyan]")
        self.assertNotEqual(p_agent, "")

    def test_pending_or_done_pane_is_not_counted_as_unread(self):
        p_pend = self.make_unread_window("parked", tma_created=0)
        self.tmux("set-option", "-pq", "-t", p_pend, "@ai_agent_pending", "waiting")
        p_done = self.make_unread_window("finished", tma_created=0)
        self.tmux("set-option", "-pq", "-t", p_done, "@ai_agent_done", "1")
        self.assertEqual(self.status(), "0")

    def test_recent_status_keeps_the_newest_complete_labels(self):
        agent = Path(self.temp.name) / "codex"
        shutil.copy2(sys.executable, agent)
        panes = {}
        for rank in (4, 2, 5, 1, 3):
            pane = self.tmux(
                "new-window", "-d", "-t", "work:", "-P", "-F", "#{pane_id}",
                str(agent), "-c", "import time; time.sleep(600)",
            )
            self.tmux("set-option", "-p", "-t", pane, "@last_visit", str(10 - rank))
            self.tmux("set-option", "-p", "-t", pane, "@ai_agent_attribute", f"{rank}北")
            panes[rank] = pane

        deadline = time.monotonic() + 3
        while self.tmux("list-panes", "-s", "-F", "#{pane_current_command}").splitlines().count("codex") < len(panes):
            self.assertLess(time.monotonic(), deadline, "agent fixtures did not start")
            time.sleep(0.02)

        current = self.tmux("display-message", "-p", "-t", "work:0", "#{pane_id}")

        def summary(width, current_pane=current):
            return subprocess.check_output(
                ["bash", PRINT_SUMMARY, str(width), current_pane], env=self.env, text=True,
            )

        clipped = summary(13)
        self.assertEqual(re.sub(r"#\[[^\]]+\]", "", clipped), "1北2北3北4北")
        self.assertIn(f"range=user|aip_{panes[1][1:]}", clipped)
        self.assertEqual(re.sub(r"#\[[^\]]+\]", "", summary(15)), "1北2北3北4北5北")
        self.assertEqual(re.sub(r"#\[[^\]]+\]", "", summary(12, panes[1])), "2北3北4北5北")

    def test_moon_counts_only_available_ranked_agents(self):
        agent = Path(self.temp.name) / "codex"
        shutil.copy2(sys.executable, agent)
        ordinary = self.tmux("display-message", "-p", "-t", "work:0", "#{pane_id}")
        panes = [
            self.tmux("new-window", "-d", "-t", "work:", "-P", "-F", "#{pane_id}",
                      str(agent), "-c", "import time; time.sleep(600)")
            for _ in range(7)
        ]
        deadline = time.monotonic() + 3
        while self.tmux("list-panes", "-a", "-F", "#{pane_current_command}").splitlines().count("codex") < len(panes):
            self.assertLess(time.monotonic(), deadline, "agent fixtures did not start")
            time.sleep(0.02)

        pending, done, unranked, *available = panes
        self.tmux("set-option", "-p", "-t", pending, "@ai_agent_pending", "wait")
        self.tmux("set-option", "-p", "-t", done, "@ai_agent_done", "1")
        self.tmux("set-option", "-p", "-t", unranked, "@ai_agent_running", "1")
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes",
                  "\n".join([ordinary, pending, done, *available, "%9999"]))

        def moon():
            return subprocess.check_output([sys.executable, PRINT_MOON], env=self.env, text=True).strip()

        self.assertEqual(moon(), "")
        self.tmux("set-option", "-g", "@auto_switch_mode_token", "first-run")
        self.assertEqual(moon(), "🌑")
        states = ["@ai_agent_background"] + ["@ai_agent_running"] * 3
        for pane, state, expected in zip(available, states, "🌒🌓🌔🌕"):
            self.tmux("set-option", "-p", "-t", pane, state, "1")
            self.assertEqual(moon(), expected)

        for pane, state, expected in zip(reversed(available), reversed(states), "🌖🌗🌘🌑"):
            self.tmux("set-option", "-pu", "-t", pane, state)
            self.assertEqual(moon(), expected)
            self.assertEqual(moon(), expected)

        first, second = available[:2]
        for pane in (first, second):
            self.tmux("set-option", "-p", "-t", pane, "@ai_agent_running", "1")
        self.assertEqual(moon(), "🌓")
        self.tmux("set-option", "-pu", "-t", second, "@ai_agent_running")
        self.assertEqual(moon(), "🌘")
        self.tmux("set-option", "-g", "@auto_switch_ranked_panes", " ".join(reversed(available)))
        self.assertEqual(moon(), "🌒")
        self.tmux("set-option", "-p", "-t", second, "@ai_agent_running", "1")
        self.assertEqual(moon(), "🌓")
        self.tmux("set-option", "-pu", "-t", first, "@ai_agent_running")
        self.assertEqual(moon(), "🌘")
        self.tmux("set-option", "-p", "-t", first, "@ai_agent_pending", "wait")
        self.assertEqual(moon(), "🌒")


if __name__ == "__main__":
    unittest.main()
