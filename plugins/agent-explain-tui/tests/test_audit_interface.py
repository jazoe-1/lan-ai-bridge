import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from project_audit import scan_project, export_audit
from tui import Chat, SessionStore, main, render
from parser import Event
from codex_launcher import LaunchResult


class AuditInterfaceTests(unittest.TestCase):
    def test_every_file_view_has_selected_details_and_unique_roles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'service.py').write_text('"""读取目录中的文本。"""\ndef read_files():\n    return []\n', encoding='utf-8')
            audit = scan_project(root)
            chat = Chat(root / '.agent-explain-chat.jsonl', None)
            store = SessionStore([Event('codex', 'result', '原会话仍在运行')])
            for view in ['architecture', 'files', 'redundancy']:
                output = io.StringIO()
                with patch('tui.shutil.get_terminal_size', return_value=os.terminal_size((160,45))), contextlib.redirect_stdout(output):
                    render(store, chat, None, 0, root, view, False, [], None, audit=audit, selected_file='service.py')
                text = output.getvalue()
                self.assertIn('PROJECT read 1/1', text)
                if view == 'files':
                    self.assertIn('service.py', text)
                    self.assertIn('读取目录中的文本', text)
                else:
                    self.assertIn('原会话仍在运行', text)
            chat.close()

    def test_file_filter_navigation_export_in_running_tui(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'alpha.py').write_text('VALUE = 1\n')
            (root / 'beta.py').write_text('VALUE = 2\n')
            steps = iter(['f', '/', *'beta.py', '\r', 'x', 'q'])
            def keyboard(timeout=.25):
                time.sleep(.06)
                return next(steps, 'q')
            output = io.StringIO()
            with patch('tui.read_key', side_effect=keyboard), contextlib.redirect_stdout(output):
                result = main(['--project-root', str(root), '--no-auto-discover'])
            self.assertEqual(result, 0)
            self.assertIn('beta.py', output.getvalue())
            report = root / '.agent-explain-audit'
            self.assertTrue((report / 'index.html').is_file())
            payload = json.loads((report / 'audit.json').read_text(encoding='utf-8'))
            self.assertEqual(payload['coverage']['read'], 2)
            self.assertTrue(payload['coverage']['inventory_complete'])

    def test_launch_codex_starts_native_launcher_before_following(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launched = LaunchResult(["codex"], "process", "test", detached=True, note="test")
            output = io.StringIO()
            with patch("tui.launch_codex", return_value=launched) as launch, patch("tui.read_key", side_effect=["q"]), contextlib.redirect_stdout(output):
                result = main(["--project-root", str(root), "--no-auto-discover", "--launch-codex", "--codex-launch-mode", "process", "--codex-arg=--model", "--codex-arg", "gpt-5"])
            self.assertEqual(result, 0)
            launch.assert_called_once_with("codex", ["--model", "gpt-5"], root.resolve(), "process", "Codex")
            self.assertIn("Codex native window launched (process)", output.getvalue())

    def test_offline_report_cannot_execute_embedded_filename_or_model_html(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'readme.md').write_text('# </script><script>alert(1)</script>\n', encoding='utf-8')
            audit = scan_project(root)
            output = root / '.agent-explain-audit'
            export_audit(audit, output)
            html = (output / 'index.html').read_text(encoding='utf-8')
            self.assertNotIn('</script><script>alert(1)</script>', html)
            self.assertIn('textContent', html)
            self.assertNotIn('innerHTML', html)
            self.assertNotIn('<script src=', html)


if __name__ == '__main__':
    unittest.main()
