import os
import subprocess
import sys
import time
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == "posix", "native POSIX terminal check runs on macOS CI")
class PosixInputTests(unittest.TestCase):
    def test_pasted_chinese_burst_is_drained_without_another_keystroke(self):
        import pty
        master, slave = pty.openpty()
        code = "import sys; sys.path.insert(0, sys.argv[1]); from tui import read_key; print('READY', flush=True); chars=[]; "
        code += "\nwhile len(chars)<7:\n key=read_key(.1)\n if key is not None: chars.append(key)\nprint(''.join(chars), flush=True)\n"
        process = subprocess.Popen([sys.executable, "-B", "-c", code, str(Path(__file__).parents[1])], stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        os.close(slave)
        try:
            self.assertEqual(process.stdout.readline().strip(), "READY")
            time.sleep(.1)
            os.write(master, "c中文追问?\r".encode("utf-8"))
            output, error = process.communicate(timeout=3)
            self.assertEqual(process.returncode, 0, error)
            self.assertIn("c中文追问?", output)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            os.close(master)
