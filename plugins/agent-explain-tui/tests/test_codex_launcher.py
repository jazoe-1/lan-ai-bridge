import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from codex_launcher import LaunchResult, codex_command, launch_codex, parse_command


class CodexLauncherTests(unittest.TestCase):
    def test_command_and_parser_keep_arguments(self):
        self.assertEqual(codex_command("codex", ["--", "?? ??"]), ["codex", "--", "?? ??"])
        parsed = parse_command('codex --model "gpt test"')
        self.assertEqual(parsed[0], "codex")
        self.assertIn("gpt test", parsed)

    def test_process_mode_starts_in_project_and_does_not_use_tui_stdin(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / "started.txt"
            code = "from pathlib import Path; Path('started.txt').write_text('ok', encoding='utf-8')"
            result = launch_codex(sys.executable, ["-c", code], root, mode="process", title="test")
            self.assertIsInstance(result, LaunchResult)
            self.assertEqual(result.mode, "process")
            self.assertFalse(result.detached)
            deadline = time.monotonic() + 4
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(marker.exists())
            if result.process is not None:
                result.process.wait(timeout=4)

    def test_missing_native_mode_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                launch_codex("does-not-exist-for-agent-explain", [], folder, mode="unknown")

    @unittest.skip("native terminal launch is a manual integration check; do not open user windows in unit tests")
    def test_windows_auto_has_a_native_or_process_fallback(self):
        pass



if __name__ == "__main__":
    unittest.main()
