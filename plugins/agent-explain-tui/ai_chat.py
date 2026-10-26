"""Independent explanation backends. No main session is resumed or edited."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from conversation_index import TranscriptDecoder


class AssistantError(Exception):
    pass


def cli_prefix(name: str, executable: str | None = None) -> list[str]:
    resolved = executable or shutil.which(name)
    if not resolved:
        raise AssistantError(f"找不到 {name} CLI；先安装并登录，或使用 --assistant local")
    path = Path(resolved)
    # npm's Windows shims lose empty/quoted JSON arguments in cmd.exe. Invoke
    # the installed Node entrypoint directly when using those standard shims.
    if path.suffix.lower() in {".cmd", ".bat", ".ps1"}:
        native = path.parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        if name == "claude" and native.is_file():
            return [str(native)]
        package = "@openai/codex/bin/codex.js" if name == "codex" else "@anthropic-ai/claude-code/cli.js"
        entry = path.parent / "node_modules" / package
        node = shutil.which("node")
        if entry.is_file() and node:
            return [node, str(entry)]
        native_cli = shutil.which(name + ".exe") if os.name == "nt" else None
        if native_cli:
            return [native_cli]
        raise AssistantError("此 CLI 启动脚本无法直接调用；用 --assistant-executable 指定原生可执行文件，或使用 --assistant-cmd")
    return [str(path)]


def assistant_argv(backend: str, executable: str | None = None) -> list[str]:
    prefix = cli_prefix(backend, executable)
    if backend == "codex":
        return prefix + ["exec", "--ephemeral", "--json", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never", "--ignore-user-config", "-c", 'approval_policy="never"', "-"]
    if backend == "claude":
        return prefix + ["-p", "--output-format", "json", "--no-session-persistence", "--tools", "", "--disable-slash-commands", "--safe-mode", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
    raise AssistantError(f"未知解释后端：{backend}")


def readable_answer(output: str, backend: str) -> str:
    if backend == "claude":
        try:
            row = json.loads(output)
        except ValueError as exc:
            raise AssistantError("Claude 没有返回预期 JSON；检查 CLI 版本与登录状态") from exc
        if row.get("is_error"):
            raise AssistantError(str(row.get("result") or row.get("errors") or "Claude 调用失败"))
        return str(row.get("result") or "").strip()
    if backend == "codex":
        decoder = TranscriptDecoder(Path("codex-independent.jsonl"), "codex")
        error = ""
        for line in output.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type") in {"error", "turn.failed"}:
                payload = row.get("error") or row
                error = str(payload.get("message", "Codex 调用失败")) if isinstance(payload, dict) else str(payload)
            decoder.feed(row)
        if error:
            raise AssistantError(error)
        return "\n\n".join(e.text for e in decoder.events if e.role == "assistant").strip()
    # A custom command may return plain text or the documented CLI formats.
    if output.lstrip().startswith("{"):
        for native in ("claude", "codex"):
            try:
                answer = readable_answer(output, native)
                if answer:
                    return answer
            except (AssistantError, AttributeError, TypeError):
                pass
        raise AssistantError("自定义命令只返回了工具事件，没有可读回答")
    return output.strip()


class AssistantRunner:
    def __init__(self, backend: str = "local", command: str | None = None, executable: str | None = None, timeout: float = 120):
        self.backend = "command" if command else backend
        self.command, self.executable, self.timeout = command, executable, timeout
        self._process = None
        self._lock = threading.Lock()
        self._closed = threading.Event()

    def ask(self, prompt: str) -> str:
        if self._closed.is_set():
            raise AssistantError("独立解释对话已关闭")
        argv = self.command or assistant_argv(self.backend, self.executable)
        # A separate working directory avoids loading this project's AGENTS.md,
        # CLAUDE.md or writing its CLI session into the watched project.
        with tempfile.TemporaryDirectory(prefix="agent-explain-") as folder:
            options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            process = subprocess.Popen(argv, shell=bool(self.command), cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, **options)
            with self._lock:
                self._process = process
            try:
                if self._closed.is_set():
                    self._terminate(process)
                    raise AssistantError("独立追问已取消")
                stdout, _stderr = process.communicate(prompt, timeout=self.timeout)
                if self._closed.is_set():
                    raise AssistantError("独立追问已取消")
                if process.returncode:
                    raise AssistantError(f"{self.backend} 退出码 {process.returncode}；请检查登录、CLI 版本或模型配置")
                answer = readable_answer(stdout, self.backend)
                if not answer:
                    raise AssistantError("外部 AI 没有返回可读回答")
                return answer
            except subprocess.TimeoutExpired as exc:
                self._terminate(process)
                process.communicate()
                raise AssistantError(f"独立 AI 超时（{self.timeout:g} 秒）") from exc
            finally:
                with self._lock:
                    self._process = None

    @staticmethod
    def _terminate(process) -> None:
        if process.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
        else:
            import signal
            os.killpg(process.pid, signal.SIGTERM)

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            process = self._process
        if process:
            self._terminate(process)
