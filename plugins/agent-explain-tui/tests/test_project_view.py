import tempfile
import unittest
import subprocess
import shutil
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from parser import Event  # noqa: E402
from project_view import architecture_cards, tree_lines, _read_git  # noqa: E402


class ProjectViewTests(unittest.TestCase):
    def test_tree_is_bounded_and_readable(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src").mkdir()
            (root / "src" / "main.py").write_text("print('ok')", encoding="utf-8")
            lines = tree_lines(root, max_depth=3)
            self.assertTrue(lines[0].endswith("/"))
            self.assertTrue(any("main.py" in line for line in lines))

    def test_architecture_includes_boundary_and_activity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bridge = root / "plugins" / "lan-file-bridge"
            tui = root / "plugins" / "agent-explain-tui"
            bridge.mkdir(parents=True)
            tui.mkdir(parents=True)
            cards = architecture_cards(root, [Event("codex", "result", "added file bridge")])
            joined = "\n".join(cards)
            self.assertIn("边界", joined)
            self.assertIn("最近 AI 活动", joined)

    def test_new_module_is_visible_beside_known_plugins(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "plugins/lan-file-bridge").mkdir(parents=True)
            module = root / "plugins/new-service"
            module.mkdir()
            (module / "README.md").write_text("# 项目搜索服务\n", encoding="utf-8")
            (module / "server.py").write_text("print('start')")
            cards = "\n".join(architecture_cards(root))
            self.assertIn("plugins/new-service", cards)
            self.assertIn("项目搜索服务", cards)
            self.assertIn("server.py", cards)
            self.assertIn("部署位置尚待确认", cards)

    @unittest.skipUnless(shutil.which("git"), "git is optional")
    def test_git_branch_and_untracked_change_are_visible_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            subprocess.run(["git", "init", "--quiet", str(root)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "checkout", "-b", "feature/explain"], check=True, capture_output=True)
            (root / "new-module.py").write_text("print('new')")
            lines = "\n".join(_read_git(root))
            self.assertIn("feature/explain", lines)
            self.assertIn("new-module.py", lines)
            self.assertFalse((root / ".git/index").exists())


if __name__ == "__main__":
    unittest.main()
