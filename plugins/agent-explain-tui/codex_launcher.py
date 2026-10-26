"""Launch a native Codex window, then let Agent Explain follow its saved session."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class LaunchResult:
    command: list[str]
    mode: str
    backend: str
    pid: int | None = None
    detached: bool = True
    note: str = ""
    process: subprocess.Popen | None = None


def _windows_command_line(command: list[str]) -> str:
    return subprocess.list2cmdline([str(part) for part in command])


def _applescript_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def codex_command(executable: str = "codex", args: list[str] | None = None) -> list[str]:
    return [executable, *(args or [])]


def _launch_windows_terminal(command: list[str], cwd: Path, title: str) -> LaunchResult:
    wt = shutil.which("wt.exe") or shutil.which("wt")
    if not wt:
        raise FileNotFoundError("Windows Terminal (wt.exe) is not available")
    # --startingDirectory is interpreted by Windows Terminal, not by a shell.
    argv = [wt, "-w", "0", "new-tab", "--title", title, "--startingDirectory", str(cwd), "--", *command]
    subprocess.Popen(argv, close_fds=True, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    return LaunchResult(command, "wt", "windows-terminal", note="Codex 已在 Windows Terminal 新标签页启动")


def _launch_conhost(command: list[str], cwd: Path, title: str) -> LaunchResult:
    # cmd.exe owns only the visible title and command; the project path is set
    # by Popen, so paths containing spaces do not need hand-written quoting.
    comspec = os.environ.get("COMSPEC", "cmd.exe")
    command_line = _windows_command_line(command)
    title_line = title.replace("^", "^^").replace("&", "^&").replace("|", "^|").replace("<", "^<").replace(">", "^>")
    script = f'title {title_line} && {command_line}'
    argv = [comspec, "/d", "/k", script]
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen(argv, cwd=str(cwd), close_fds=True, creationflags=flags)
    return LaunchResult(command, "conhost", "windows-console", process.pid, note="Codex 已在独立 Windows 控制台启动")


def _launch_macos_terminal(command: list[str], cwd: Path, title: str) -> LaunchResult:
    osascript = shutil.which("osascript")
    if not osascript:
        raise FileNotFoundError("macOS osascript is not available")
    command_line = shlex.join([str(part) for part in command])
    script = f'tell application "Terminal" to do script {_applescript_quote(f"cd {shlex.quote(str(cwd))}; exec {command_line}")}'
    subprocess.Popen([osascript, "-e", script], close_fds=True, start_new_session=True)
    return LaunchResult(command, "terminal", "macos-terminal", note="Codex 已在 macOS Terminal 新窗口启动")


def _launch_process(command: list[str], cwd: Path) -> LaunchResult:
    options = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        options["start_new_session"] = True
    process = subprocess.Popen(command, cwd=str(cwd), close_fds=True, **options)
    return LaunchResult(command, "process", "direct-process", process.pid, detached=False, note="Codex 已作为独立子进程启动；其输出由它自己的进程处理", process=process)


def launch_codex(executable: str = "codex", args: list[str] | None = None, cwd: str | Path = ".", mode: str = "auto", title: str = "Codex") -> LaunchResult:
    """Start Codex without taking over its stdin.

    ``auto`` prefers Windows Terminal, then a new Windows console, and uses
    Terminal.app on macOS. ``process`` is a deterministic fallback for scripts
    and tests; it remains a separate process but shares no TUI input.
    """
    base = Path(cwd).expanduser().resolve()
    if not base.is_dir():
        raise NotADirectoryError(str(base))
    command = codex_command(executable, args)
    if not command or not command[0]:
        raise ValueError("Codex executable is empty")
    requested = mode
    if mode == "auto":
        if os.name == "nt":
            mode = "wt" if (shutil.which("wt.exe") or shutil.which("wt")) else "conhost"
        elif sys.platform == "darwin":
            mode = "terminal" if shutil.which("osascript") else "process"
        else:
            mode = "process"
    try:
        if mode == "wt":
            result = _launch_windows_terminal(command, base, title)
        elif mode == "conhost":
            result = _launch_conhost(command, base, title)
        elif mode == "terminal":
            result = _launch_macos_terminal(command, base, title)
        elif mode == "process":
            result = _launch_process(command, base)
        else:
            raise ValueError(f"unknown Codex launch mode: {requested}")
    except (FileNotFoundError, OSError):
        if requested == "auto" and mode != "process":
            result = _launch_process(command, base)
            result.note = f"原生终端启动不可用，已回退到独立进程：{result.note}"
        else:
            raise
    return result


def parse_command(value: str) -> list[str]:
    """Parse an optional user command using the host platform's quoting rules."""
    if not value.strip():
        raise ValueError("Codex command is empty")
    # Parse the user-facing command consistently; Windows Terminal receives
    # the resulting argv directly, so quotes should not reach the executable.
    return shlex.split(value, posix=True)
