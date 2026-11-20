"""Exercise the live local web app in an isolated headless development browser.

Requires websocket-client for development only. Never attaches to a user browser
profile. Default screenshots use clearly labelled synthetic project/conversations;
--url can capture an already-running local project into a private output folder.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from web_app import LocalServer, Reader


class Browser:
    def __init__(self, executable, profile):
        import websocket
        command = [executable, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--user-data-dir="+str(profile), "--remote-debugging-port=0", "--remote-allow-origins=http://localhost", "--window-size=1600,1100", "about:blank"]
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        self.process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        marker = profile / "DevToolsActivePort"
        end = time.monotonic()+15
        while not marker.exists() and time.monotonic() < end:
            time.sleep(.1)
        port = marker.read_text().splitlines()[0]
        with urllib.request.urlopen("http://127.0.0.1:"+port+"/json", timeout=5) as response:
            target = next(row for row in json.load(response) if row.get("type") == "page")
        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"], origin="http://localhost", timeout=15)
        self.sequence = 0
        self.errors = []
        self.command("Page.enable")
        self.command("Runtime.enable")

    def command(self, method, params=None):
        self.sequence += 1
        self.ws.send(json.dumps({"id": self.sequence, "method": method, "params": params or {}}))
        while True:
            row = json.loads(self.ws.recv())
            if row.get("method") == "Runtime.exceptionThrown":
                self.errors.append(row["params"]["exceptionDetails"])
            if row.get("id") == self.sequence:
                if "error" in row:
                    raise RuntimeError(row["error"])
                return row.get("result", {})

    def evaluate(self, expression):
        row = self.command("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in row:
            raise RuntimeError(row["exceptionDetails"])
        return row.get("result", {}).get("value")

    def wait(self, expression, timeout=12):
        end = time.monotonic()+timeout
        while time.monotonic() < end:
            if self.evaluate("Boolean("+expression+")"):
                return
            time.sleep(.1)
        raise RuntimeError("Browser condition not met: "+expression)

    def screenshot(self, destination):
        result = self.command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        destination.write_bytes(base64.b64decode(result["data"]))

    def close(self):
        try:
            self.command("Browser.close")
        except Exception:
            pass
        self.ws.close()
        try:
            self.process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    parser.add_argument("--url", help="existing local reader URL; default: isolated synthetic project")
    parser.add_argument("--output", default=str(Path(__file__).parent))
    args = parser.parse_args()
    executable = args.browser or shutil.which("msedge") or shutil.which("chromium") or shutil.which("google-chrome")
    if not executable and os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
        executable = str(candidate) if candidate.is_file() else None
    if not executable and sys.platform == "darwin":
        candidate = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        executable = str(candidate) if candidate.is_file() else None
    if not executable:
        parser.error("provide --browser pointing to a headless Edge/Chrome/Chromium")
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    records, server, reader, browser = [], None, None, None
    with tempfile.TemporaryDirectory(prefix="agent-web-qa-", ignore_cleanup_errors=True) as folder:
        temporary = Path(folder)
        try:
            if args.url:
                url = args.url
            else:
                project = temporary / "Lapwing-界面演示"
                project.mkdir()
                files = {
                    "app/main.py": '"""协调会话读取与文件扫描。"""\nfrom services.file_reader import collect\nfrom adapters.codex import read_session\nif __name__ == "__main__":\n    collect(".")\n    read_session()\n',
                    "services/file_reader.py": '"""收集目录中的文件名称，提供给项目索引。"""\nfrom pathlib import Path\ndef collect(root):\n    result = []\n    for path in Path(root).iterdir():\n        if path.is_file():\n            result.append(path.name)\n    return sorted(result)\n',
                    "services/file_reader_legacy.py": '"""历史支线中的目录读取实现，待核对是否仍有入口。"""\nfrom pathlib import Path\ndef legacy_collect(root):\n    result = []\n    for path in Path(root).iterdir():\n        if path.is_file():\n            result.append(path.name)\n    return sorted(result)\n',
                    "adapters/codex.py": '"""只读接入 Codex 保存的项目会话。"""\ndef read_session():\n    return []\n',
                    "web/reader.js": '// 展示项目地图与可读对话，独立追问不进入主会话。\nexport function showProject(project) { return project.name; }\n',
                    "tests/test_reader.py": '"""验证文件信息与会话增量更新。"""\nfrom services.file_reader import collect\ndef test_files():\n    assert callable(collect)\n',
                    "README.md": "# 合成演示项目，非用户源码\n\n用于验证实时网页的浏览器交互。\n\n## 架构\n\n`读取会话 → 索引文件 → 展示概览`\n\n- `app/`：协调文件和会话扫描。\n- `adapters/`：读取原生会话记录。\n- `services/`：为项目索引收集文件。\n\n## 启动\n\n```sh\npython app/main.py\n```\n",
                }
                for name, text in files.items():
                    file = project / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text(text, encoding="utf-8")
                codex = temporary / "codex"
                log = codex / "sessions" / "demo.jsonl"
                log.parent.mkdir(parents=True)
                def message(text, phase="commentary", role="assistant"):
                    return {"type": "response_item", "payload": {"type": "message", "role": role, "phase": phase, "content": [{"type": "output_text", "text": text}]}}
                rows = [{"type": "session_meta", "payload": {"cwd": str(project), "id": "demo-session"}}, {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "one"}},
                        message("请让项目阅读器能独立运行，并接入正在工作的 Codex。", role="user"),
                        message("准备核对会话来源和文件职责，保留主窗口的交互方式。阅读器会分别跟随文件变化和新保存的消息。"),
                        message("已接通独立阅读与会话增量更新。项目文件保持只读；发现历史文件读取脚本与当前实现相似，已列为候选，尚未认定可以删除。", "final_answer"),
                        message("下一步把架构、逐文件职责和重复证据分层展示。先让用户看懂当前进展，再按需展开代码；解释可以关闭。")]
                rows.extend([
                    {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "synthetic-edit", "input": "*** Begin Patch\n*** Update File: services/file_reader.py\n@@\n-    return result\n+    return sorted(result)\n*** End Patch"}},
                    {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "synthetic-edit", "output": "Success. Updated the following files:\nM services/file_reader.py"}},
                    {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "synthetic-check", "arguments": json.dumps({"cmd": "python -m unittest"})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "synthetic-check", "output": "Process exited with code 0\nOutput:\nOK"}},
                ])
                log.write_text("".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows), encoding="utf-8")
                reader = Reader(project, storage=temporary / "storage", conversation_options={"include_project": False, "codex_home": codex, "claude_home": temporary / "claude"}, source_options={"interval": .1})
                reader.start(.05)
                server = LocalServer(reader)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                end = time.monotonic()+5
                while not reader.source.snapshot().complete and time.monotonic() < end:
                    time.sleep(.02)
                url = server.url
            browser = Browser(executable, temporary / "profile")
            browser.command("Page.navigate", {"url": url})
            browser.wait("document.querySelector('#content .stats') && document.querySelector('#connection').textContent.includes('正常')")
            for page in ["overview", "conversations", "architecture", "files", "duplicates", "chat"]:
                browser.evaluate(f"document.querySelector('[data-page=\"{page}\"]').click()")
                condition = {"overview": "document.querySelector('#content .stats')", "conversations": "document.querySelector('.message')", "architecture": "document.querySelector('.collaboration-diagram')", "files": "document.querySelector('.file-row')", "duplicates": "document.querySelector('.duplicate-card') || document.querySelector('#content .empty-state')", "chat": "document.querySelector('#chat-question')"}[page]
                browser.wait(condition)
                if page in {"overview", "conversations"} and not args.url:
                    browser.wait("document.querySelector('.work-objective')?.textContent.includes('接入正在工作的 Codex')")
                if page == "overview" and not args.url:
                    browser.wait("document.querySelector('.turn-change-labels')?.textContent.includes('services/file_reader.py') && document.querySelector('.turn-check')?.textContent.includes('通过')")
                    browser.evaluate("document.querySelector('.turn-diff button').click()")
                    browser.wait("document.querySelector('.turn-diff pre')?.textContent.includes('+    return sorted(result)')")
                    browser.evaluate("document.querySelector('.turn-diff button').click()")
                if page == "files" and not args.url:
                    browser.wait("[...document.querySelectorAll('.file-role')].some(n=>n.textContent.includes('收集目录中的文件名称'))")
                    browser.evaluate("[...document.querySelectorAll('.file-row')].find(n=>n.querySelector('.file-path')?.textContent==='services/file_reader.py').click()")
                    browser.wait("document.querySelector('.detail-header h2')?.textContent==='file_reader.py'")
                if page == "chat" and not args.url:
                    browser.evaluate("document.querySelector('#chat-question').value='这个脚本与历史实现相似，为什么不能直接删除？'; document.querySelector('#chat-question').dispatchEvent(new Event('input')); document.querySelector('.chat-input').requestSubmit()")
                    browser.wait("document.querySelector('.chat-answer')")
                time.sleep(.2)
                screenshot = output / ("web-"+page+".png")
                browser.screenshot(screenshot)
                records.append({"file": screenshot.name, "page": page, "kind": "actual live local HTTP app in isolated browser", "data": "private existing project" if args.url else "labelled synthetic project and messages; no real AI calls"})
                if page == "architecture":
                    if not args.url:
                        browser.wait("document.querySelector('.architecture-chain')?.textContent.includes('索引文件')")
                        browser.wait("document.querySelector('.collaboration-edge .evidence-row .path-link')")
                    browser.evaluate("document.querySelector('[data-map-mode=\"journey\"]').click()")
                    browser.wait("document.querySelector('.journey-steps')")
                    browser.screenshot(output / "web-business-flow.png")
                    records.append({"file": "web-business-flow.png", "page": "business-flow", "kind": "business steps and source evidence", "data": "private existing project" if args.url else "labelled synthetic project"})
                    browser.evaluate("document.querySelector('[data-map-mode=\"structure\"]').click()")
                    browser.wait("document.querySelector('.mind-node.folder')")
                    screenshot = output / "web-folder-map.png"
                    browser.screenshot(screenshot)
                    records.append({"file": screenshot.name, "page": "folder-mindmap", "kind": "actual directory mind map", "data": "private existing project" if args.url else "labelled synthetic project"})
                    if not args.url:
                        browser.wait("document.querySelector('.mind-node[data-path=\"services\"] .mind-note')?.textContent.includes('为项目索引收集文件')")
                        initial = browser.evaluate("document.querySelectorAll('.mind-node').length")
                        browser.evaluate("document.querySelector('[data-expand=\"services\"]').dispatchEvent(new MouseEvent('click', {bubbles:true}))")
                        browser.wait(f"document.querySelectorAll('.mind-node').length>{initial}")
                        before_zoom = browser.evaluate("document.querySelector('.mind-zoom').textContent")
                        browser.evaluate("document.querySelector('[aria-label=\"放大思维导图\"]').click()")
                        browser.wait("document.querySelector('.mind-zoom').textContent!=="+json.dumps(before_zoom))
                        old_transform = browser.evaluate("document.querySelector('.mind-canvas>g').getAttribute('transform')")
                        point = browser.evaluate("(()=>{const r=document.querySelector('.mind-canvas').getBoundingClientRect();return {x:r.x+40,y:r.y+85}})()")
                        browser.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": point["x"], "y": point["y"], "button": "left", "clickCount": 1})
                        browser.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": point["x"]+75, "y": point["y"]+30, "buttons": 1})
                        browser.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": point["x"]+75, "y": point["y"]+30, "button": "left", "clickCount": 1})
                        browser.wait("document.querySelector('.mind-canvas>g').getAttribute('transform')!=="+json.dumps(old_transform))
                    browser.evaluate("document.querySelector('[data-map-mode=\"files\"]').click()")
                    browser.wait("document.querySelector('#map-search') && document.querySelector('.mind-node')")
                    if not args.url:
                        browser.evaluate("document.querySelector('[data-expand=\"services\"]').dispatchEvent(new MouseEvent('click', {bubbles:true}))")
                        browser.wait("document.querySelector('.mind-node[data-path=\"services/file_reader.py\"]')")
                        browser.evaluate("document.querySelector('.mind-node[data-path=\"services/file_reader.py\"]').dispatchEvent(new MouseEvent('click', {bubbles:true}))")
                        browser.wait("document.querySelector('.mind-drawer .detail-header h2')?.textContent==='file_reader.py'")
                        browser.wait("document.querySelector('.mind-node .duplicate')")
                        # The map must keep expansion, zoom and selection during a live source update.
                        map_version = browser.evaluate("ui.state.source_version")
                        map_zoom = browser.evaluate("document.querySelector('.mind-zoom').textContent")
                        with (project / "services/file_reader.py").open("a", encoding="utf-8") as handle:
                            handle.write("\n# Live map refresh verification\n")
                        browser.wait(f"ui.state.source_version>{map_version}")
                        browser.wait("document.querySelector('.mind-drawer .detail-header h2')?.textContent==='file_reader.py'")
                        browser.wait("document.querySelector('.mind-node[data-path=\"services/file_reader.py\"].selected') && document.querySelector('.mind-zoom').textContent==="+json.dumps(map_zoom))
                    time.sleep(.2)
                    screenshot = output / "web-file-map.png"
                    browser.screenshot(screenshot)
                    records.append({"file": screenshot.name, "page": "file-mindmap", "kind": "actual interactive SVG mind map in live app", "data": "private existing project" if args.url else "labelled synthetic project; duplicate badges and real file drawer"})
            if not args.url:
                # A large branch is paged without silently dropping scripts.
                generated = project / "many"
                generated.mkdir()
                for index in range(19):
                    (generated / f"part_{index:02}.py").write_text(f"VALUE = {index}\n", encoding="utf-8")
                end = time.monotonic()+6
                while not any(f.path == "many/part_18.py" for f in reader.source.snapshot().files) and time.monotonic() < end:
                    time.sleep(.05)
                browser.evaluate("document.querySelector('[data-page=\"architecture\"]').click()")
                browser.wait("document.querySelector('#map-search')")
                browser.evaluate("document.querySelector('#map-search').value='many/part_'; document.querySelector('#map-search').dispatchEvent(new Event('input'))")
                browser.wait("document.querySelector('.mind-node[data-path=\"many/part_00.py\"]')")
                seen = set()
                for page_index in range(3):
                    browser.wait(f"document.querySelector('.mind-node[data-path=\"many/part_{page_index*8:02}.py\"]')")
                    seen.update(browser.evaluate("[...document.querySelectorAll('.mind-node.file')].map(n=>n.dataset.path)"))
                    if page_index < 2:
                        browser.evaluate("[...document.querySelectorAll('.mind-node.pager')].find(n=>n.dataset.path.endsWith(':next')).dispatchEvent(new MouseEvent('click', {bubbles:true}))")
                if len(seen) != 19:
                    raise RuntimeError("Mind-map pagination lost scripts")
                browser.evaluate("document.querySelector('[data-page=\"conversations\"]').click()")
                browser.wait("document.querySelector('.message')")
                with log.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(message('<script>window.__injected=true</script><img src=x onerror="window.__injected=true">'), ensure_ascii=False)+"\n")
                browser.wait("document.querySelector('#content').textContent.includes('<script>window.__injected')")
                if not browser.evaluate("window.__injected===undefined && document.images.length===0"):
                    raise RuntimeError("Project conversation text was interpreted as HTML")
                with log.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(message("实时验证：新保存的消息已进入网页，无需刷新。"), ensure_ascii=False)+"\n")
                browser.wait("document.querySelector('#content').textContent.includes('实时验证：新保存的消息')")
                browser.evaluate("document.querySelector('#knowledge-toggle').click(); document.querySelector('[data-page=\"overview\"]').click()")
                browser.wait("document.querySelector('#content .stats') && !document.querySelector('.knowledge-card')")
                browser.command("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False})
                time.sleep(.3)
                if not browser.evaluate("document.documentElement.scrollWidth<=innerWidth+1"):
                    raise RuntimeError("Mobile layout overflows horizontally")
                browser.screenshot(output / "web-mobile.png")
                records.append({"file": "web-mobile.png", "page": "overview-mobile", "kind": "actual responsive live web app", "data": "labelled synthetic project and messages"})
                browser.evaluate("document.querySelector('[data-page=\"architecture\"]').click()")
                browser.wait("document.querySelector('.mind-canvas')")
                if not browser.evaluate("document.documentElement.scrollWidth<=innerWidth+1"):
                    raise RuntimeError("Mobile mind map layout overflows horizontally")
            if browser.errors:
                raise RuntimeError("Browser exceptions: "+json.dumps(browser.errors)[:2000])
            (output / "web-capture.json").write_text(json.dumps({"records": records, "runtime_errors": browser.errors, "checks": "navigation, mind-map branch expansion, zoom, pointer drag, map switching, duplicate badges, file drawer, file selection, live append, independent local follow-up, knowledge toggle, responsive layout" if not args.url else "existing project navigation and two live mind maps"}, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"screenshots": len(records), "output": str(output), "result": "passed"}))
        finally:
            if browser:
                browser.close()
            if server:
                server.shutdown()
                server.server_close()
            if reader:
                reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
