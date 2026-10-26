"""Capture the real TUI running in a Windows console, using labelled demo sessions.

Requires Pillow only for capture. It runs tui.main, sends actual UI key events
through its input function, and crops only its own visible terminal window.
No user session contents, account UI or other desktop windows are captured.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
PROJECT = PLUGIN.parents[1]
TITLE = "Agent Explain - REAL RUNTIME - DEMO DATA"


def driver(folder: Path):
    sys.path.insert(0, str(PLUGIN))
    import tui
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetConsoleWindow.restype = wintypes.HWND
    kernel.SetConsoleTitleW(TITLE)
    kernel.SetConsoleOutputCP(65001)
    kernel.SetConsoleCP(65001)
    hwnd = kernel.GetConsoleWindow()
    # Set a legible console geometry, without changing global terminal settings.
    os.system("mode con: cols=132 lines=38")
    actual_render = tui.render
    serial = 0
    last_control = -1
    queue = []

    def render(*args, **kwargs):
        nonlocal serial
        actual_render(*args, **kwargs)
        serial += 1
        state = {"serial": serial, "view": args[5], "hwnd": hwnd, "messages": len(tui.visible_events(args[0].snapshot())), "audit_complete": args[11].complete if len(args) > 11 else False}
        (folder / "frame.json").write_text(json.dumps(state), encoding="utf-8")

    def read_key(timeout=0.25):
        nonlocal last_control
        control = folder / "control.json"
        if control.exists():
            try:
                row = json.loads(control.read_text(encoding="utf-8"))
                if row["serial"] != last_control:
                    queue.extend(row["keys"])
                    last_control = row["serial"]
            except ValueError:
                pass
        if queue:
            key = queue.pop(0)
            with (folder / "keys.log").open("a", encoding="utf-8") as log:
                log.write(repr(key) + "\n")
            return key
        time.sleep(timeout)
        return None

    def append():
        # A real background writer proves both existing files continue to be
        # followed after the TUI has loaded their historical rows.
        time.sleep(2)
        for agent in ("codex", "claude"):
            path = folder / (agent + ".jsonl")
            row = {"agent": agent, "phase": "result", "text": f"[演示] {agent} 新消息已实时进入；JSONL 追加读取，无需按 r。", "timestamp": "2026-10-08T14:00:09Z"}
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    tui.render, tui.read_key = render, read_key
    threading.Thread(target=append, daemon=True).start()
    try:
        return tui.main(["--project-root", str(PROJECT), "--no-auto-discover", "--conversation-file", str(folder / "codex.jsonl"), "--conversation-file", str(folder / "claude.jsonl"), "--chat-file", str(folder / "independent.jsonl")])
    except Exception:
        (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise


def main():
    if os.name != "nt":
        raise SystemExit("Actual window capture is for Windows; use a terminal screenshot on macOS.")
    if len(sys.argv) == 3 and sys.argv[1] == "--driver":
        return driver(Path(sys.argv[2]))
    from PIL import ImageGrab
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.SetProcessDPIAware()
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    with tempfile.TemporaryDirectory(prefix="agent-explain-capture-") as folder_name:
        folder = Path(folder_name)
        for agent in ("codex", "claude"):
            rows = [
                {"agent": agent, "phase": "preparation", "text": f"[演示数据] {agent} 准备检查项目和 MCP 文件访问。", "timestamp": "2026-10-08T14:00:01Z"},
                {"agent": agent, "phase": "command", "text": "HIDDEN_COMMAND_SHOULD_NOT_APPEAR", "timestamp": "2026-10-08T14:00:02Z"},
                {"agent": agent, "phase": "result", "text": f"[演示数据] {agent} 已完成读取；MCP 服务只开放授权目录。", "timestamp": "2026-10-08T14:00:03Z"},
            ]
            (folder / (agent + ".jsonl")).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        # Explicit legacy conhost gives capture a real own window, even when
        # Windows Terminal is the system's default terminal application.
        process = subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32/conhost.exe"), sys.executable, "-B", str(Path(__file__)), "--driver", str(folder)], creationflags=subprocess.CREATE_NEW_CONSOLE, env=dict(os.environ, PYTHONUTF8="1"))
        control_serial = 0
        def send(keys):
            nonlocal control_serial
            control_serial += 1
            (folder / "control.json").write_text(json.dumps({"serial": control_serial, "keys": keys}), encoding="utf-8")

        def wait_for(view, messages=0):
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    state = json.loads((folder / "frame.json").read_text())
                    if state["view"] == view and state["messages"] >= messages and state.get('audit_complete'):
                        return state
                except (OSError, ValueError):
                    pass
                if process.poll() is not None:
                    details = (folder / "error.log").read_text(encoding="utf-8") if (folder / "error.log").exists() else (folder / "keys.log").read_text(encoding="utf-8")
                    raise RuntimeError(f"Console driver exited: {process.returncode}\n{details}")
                time.sleep(0.1)
            raise RuntimeError("Console frame did not arrive")

        records = []
        def capture(view, filename, messages=0):
            state = wait_for(view, messages)
            hwnd = state["hwnd"]
            if not user.IsWindowVisible(hwnd):
                raise RuntimeError("The console window is not visible; refusing to produce a synthetic screenshot")
            user.ShowWindow(hwnd, 9)
            user.SetForegroundWindow(hwnd)
            time.sleep(0.5)
            rect, origin = wintypes.RECT(), wintypes.POINT()
            if not user.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)) or not user.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(origin)):
                raise RuntimeError("Could not locate own terminal window")
            screenshot = ImageGrab.grab(bbox=(origin.x, origin.y, origin.x + rect.right, origin.y + rect.bottom), all_screens=True)
            screenshot.save(HERE / filename)
            records.append({"file": filename, "view": view, "messages": state["messages"], "pixels": list(screenshot.size), "kind": "actual Windows console window", "data": "labelled synthetic demo events; no user transcripts"})
        try:
            capture("live", "runtime-live.png", 10)
            send(["v"])
            capture("tree", "runtime-tree.png")
            send(["v"])
            capture("architecture", "runtime-architecture.png")
            send(["f", "/", *"project_audit.py", "\r"])
            capture("files", "runtime-files.png")
            send(["b"])
            capture("redundancy", "runtime-redundancy.png")
            send(["o"])
            capture("conversations", "runtime-conversations.png")
            send(["c", *"MCP 为什么适合这个文件桥？", "\r"])
            capture("chat", "runtime-followup.png", 11)
            send(["v", "k"])
            capture("live", "runtime-knowledge-off.png")
            (HERE / "runtime-capture.json").write_text(json.dumps({"captured": time.strftime("%Y-%m-%d %H:%M:%S"), "frames": records}, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(records, ensure_ascii=False, indent=2))
        finally:
            send(["q"])
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
