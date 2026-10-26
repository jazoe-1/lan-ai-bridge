import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import codex_follow
from codex_launcher import LaunchResult


class CodexFollowTests(unittest.TestCase):
    def test_platform_entry_scripts_are_present(self):
        root = Path(__file__).parents[1] / "bin"
        unix = (root / "codex-follow").read_bytes()
        windows = (root / "codex-follow.cmd").read_bytes()
        self.assertTrue(unix.startswith(b"#!/usr/bin/env sh\n"))
        self.assertFalse(unix.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(windows.startswith(b"@echo off"))

    def test_state_path_isolated_by_project(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {codex_follow.STATE_DIR_ENV: folder}
            first = codex_follow.project_state_path(Path(folder) / "one", env)
            second = codex_follow.project_state_path(Path(folder) / "two", env)
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, second.parent)

    def test_sidecar_command_forwards_every_argument(self):
        root = Path("C:/work/project")
        command = codex_follow.sidecar_command(root, "C:/Tools/codex.exe", ["--model", "gpt test", "--dangerously-bypass"])
        self.assertIn("--launch-codex", command)
        self.assertIn("--codex-arg=--model", command)
        self.assertIn("--codex-arg=gpt test", command)
        self.assertIn("--codex-arg=--dangerously-bypass", command)
        self.assertEqual(command[command.index("--codex-executable") + 1], "C:/Tools/codex.exe")

    def test_real_executable_override_rejects_the_wrapper(self):
        with tempfile.TemporaryDirectory() as folder:
            real = Path(folder) / "codex.exe"
            real.write_text("", encoding="utf-8")
            self.assertEqual(codex_follow.resolve_codex({codex_follow.CODEX_ENV: str(real)}), str(real.resolve()))
            with patch.object(codex_follow, "_wrapper_paths", return_value={real}):
                with self.assertRaises(RuntimeError):
                    codex_follow.resolve_codex({codex_follow.CODEX_ENV: str(real)})

    def test_first_project_invocation_starts_one_sidecar(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            root.mkdir()
            state_dir = Path(folder) / "state"
            process = Mock(pid=43121)
            process.wait.return_value = 0
            env = {codex_follow.CODEX_ENV: sys.executable, codex_follow.STATE_DIR_ENV: str(state_dir)}
            with patch.object(codex_follow.subprocess, "Popen", return_value=process) as popen:
                result = codex_follow.main(["--model", "gpt test"], env=env, cwd=root)
            self.assertEqual(result, 0)
            command = popen.call_args.args[0]
            self.assertIn("--launch-codex", command)
            self.assertIn("--codex-arg=--model", command)
            self.assertIn("--codex-arg=gpt test", command)
            self.assertFalse(codex_follow.project_state_path(root, env).exists())
            child_env = popen.call_args.kwargs["env"]
            self.assertEqual(child_env[codex_follow.ACTIVE_ENV], "1")

    def test_existing_project_sidecar_opens_another_native_window(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            root.mkdir()
            state_dir = Path(folder) / "state"
            marker = codex_follow.project_state_path(root, {codex_follow.STATE_DIR_ENV: str(state_dir)})
            marker.parent.mkdir()
            marker.write_text(json.dumps({"pid": os.getpid(), "project": str(root)}), encoding="utf-8")
            env = {codex_follow.CODEX_ENV: sys.executable, codex_follow.STATE_DIR_ENV: str(state_dir)}
            result = LaunchResult([sys.executable], "wt", "test", detached=True)
            with patch.object(codex_follow, "launch_codex", return_value=result) as launch, patch.object(codex_follow.subprocess, "Popen") as popen:
                self.assertEqual(codex_follow.main(["--model", "gpt"], env=env, cwd=root), 0)
            launch.assert_called_once_with(str(Path(sys.executable).resolve()), ["--model", "gpt"], root.resolve(), mode="auto", title="Codex")
            popen.assert_not_called()

    def test_active_guard_runs_codex_directly_without_a_sidecar(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = {codex_follow.CODEX_ENV: sys.executable, codex_follow.ACTIVE_ENV: "1"}
            completed = Mock(returncode=7)
            with patch.object(codex_follow.subprocess, "run", return_value=completed) as run:
                result = codex_follow.main(["--version"], env=env, cwd=root)
            self.assertEqual(result, 7)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], [str(Path(sys.executable).resolve()), "--version"])


if __name__ == "__main__":
    unittest.main()
