"""DSH TMA names: projection cache, session-log fallback and title cleanup."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


WRAPPER = Path(__file__).resolve().parents[1] / "wrapper/default"
sys.path.insert(0, str(WRAPPER))
spec = importlib.util.spec_from_file_location("session_names", str(WRAPPER / "session_names.py"))
names = importlib.util.module_from_spec(spec)
spec.loader.exec_module(names)


class DshNameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        env = patch.dict(os.environ, {"DSH_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)

    def cache_title(self, session_id, title):
        row = {"record": {"rows": {"title": {"val": title}}}}
        path = self.home / "storages/session_projcache/sessions" / f"{session_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row))

    def test_title_comes_from_projection_cache(self):
        session_id = "11111111-1111-5111-8111-111111111111"
        self.cache_title(session_id, "install dsh")
        self.assertEqual(names.dsh_title(session_id), "install dsh")

    def test_clean_name_drops_prompt_marker_and_quotes(self):
        self.assertEqual(names.clean_name("› 今天又去和教练一起吃饭了"), "今天又去和教练一起吃饭了")
        self.assertEqual(names.clean_name('"Check the mihomo config"'), "Check the mihomo config")
        self.assertEqual(names.clean_name("  spaced   out  "), "spaced out")

    @unittest.skipUnless(shutil.which("zstd"), "zstd is required to read DSH sessions")
    def test_title_falls_back_to_session_log(self):
        session_id = "22222222-2222-5222-8222-222222222222"
        directory = self.home / "sessions/--home-xiaoyang-deploy--" / session_id
        directory.mkdir(parents=True)
        rows = [{"type": "session", "id": session_id},
                {"type": "session/title", "data": {"title": "› diary work"}}]
        raw = ("\n".join(json.dumps(row) for row in rows) + "\n").encode()
        packed = subprocess.run(["zstd", "-q", "-c"], input=raw, capture_output=True, check=True)
        (directory / "session.v4.jsonl.zstd").write_bytes(packed.stdout)
        self.assertEqual(names.dsh_title(session_id), "diary work")

    def test_unknown_session_has_no_name(self):
        self.assertEqual(names.dsh_title("33333333-3333-5333-8333-333333333333"), "")
        self.assertEqual(names.dsh_title(""), "")

    def test_window_name_is_the_last_fallback(self):
        # No session title anywhere: the TMA keeps the window name it was given.
        session_id = "44444444-4444-5444-8444-444444444444"
        self.assertEqual(names.dsh_title(session_id), "")
        self.assertEqual(names.clean_name("livesync-headless"), "livesync-headless")


if __name__ == "__main__":
    unittest.main()
