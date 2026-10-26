"""Safe codex-follow entry point.

The command keeps the user's original ``codex`` executable untouched. The first
invocation for a project owns the terminal sidecar; later invocations reuse it
and open another native Codex window whose session is discovered by that sidecar.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

from codex_launcher import launch_codex

ACTIVE_ENV = "CODEX_FOLLOW_ACTIVE"
CODEX_ENV = "CODEX_FOLLOW_CODEX"
STATE_DIR_ENV = "CODEX_FOLLOW_STATE_DIR"


def project_state_path(project_root: str | Path, env: Mapping[str, str] | None = None) -> Path:
    """Return a per-project marker outside the project tree."""
    values = env or os.environ
    state_root = Path(values.get(STATE_DIR_ENV) or (Path(tempfile.gettempdir()) / "agent-explain-follow"))
    normalized = os.path.normcase(str(Path(project_root).resolve()))
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
    return state_root / f"{digest}.json"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) is not a harmless liveness probe on Windows. Query
        # the process handle instead so a follow invocation cannot disturb the
        # console process group or its child startup.
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x00100000 | 0x00001000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read_state(path: Path) -> dict[str, object] | None:
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError, TypeError):
        return None
    return row if isinstance(row, dict) else None


def sidecar_is_alive(path: Path) -> bool:
    row = _read_state(path)
    try:
        pid = int(row.get("pid", 0)) if row else 0
    except (TypeError, ValueError):
        pid = 0
    return bool(row and _pid_alive(pid))


def _claim_state(path: Path, project_root: Path) -> bool:
    """Atomically claim the sidecar slot, removing stale markers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        if path.exists():
            if sidecar_is_alive(path):
                return False
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                return False
        payload = {"pid": os.getpid(), "project": str(project_root), "kind": "launcher"}
        try:
            with path.open("x", encoding="utf-8") as handle:
                json.dump(payload, handle)
            return True
        except FileExistsError:
            continue
        except OSError:
            return False
    return False


def _write_state(path: Path, pid: int, project_root: Path) -> None:
    path.write_text(json.dumps({"pid": pid, "project": str(project_root), "kind": "tui"}), encoding="utf-8")


def _remove_owned_state(path: Path, pid: int) -> None:
    row = _read_state(path)
    try:
        owner = int(row.get("pid", 0)) if row else 0
    except (TypeError, ValueError):
        owner = 0
    if owner == pid:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _wrapper_paths() -> set[Path]:
    root = Path(__file__).resolve()
    return {root, root.parent / "bin" / "codex-follow", root.parent / "bin" / "codex-follow.cmd"}


def resolve_codex(env: Mapping[str, str] | None = None) -> str:
    values = env or os.environ
    requested = values.get(CODEX_ENV, "codex")
    candidate = shutil.which(requested) if not Path(requested).is_file() else requested
    if not candidate:
        raise FileNotFoundError("cannot find codex; set CODEX_FOLLOW_CODEX to the real executable")
    try:
        resolved = Path(candidate).resolve()
    except OSError:
        resolved = Path(candidate)
    if resolved in {path.resolve() for path in _wrapper_paths() if path.exists()}:
        raise RuntimeError("CODEX_FOLLOW_CODEX points to codex-follow itself; choose the real Codex executable")
    return str(resolved)


def sidecar_command(project_root: Path, codex: str, args: Sequence[str]) -> list[str]:
    reader = Path(__file__).with_name("web_app.py")
    command = [
        sys.executable,
        str(reader),
        "--project-root",
        str(project_root),
        "--launch-codex",
        "--codex-executable",
        codex,
        "--assistant",
        "codex",
    ]
    # The equals form permits arguments beginning with '-' to pass argparse.
    command.extend(f"--codex-arg={arg}" for arg in args)
    return command


def _direct_codex(codex: str, args: Sequence[str], project_root: Path, env: Mapping[str, str]) -> int:
    completed = subprocess.run([codex, *args], cwd=str(project_root), env=dict(env), check=False)
    return int(completed.returncode)


def _open_additional_codex(codex: str, args: Sequence[str], project_root: Path) -> int:
    launch_codex(codex, list(args), project_root, mode="auto", title="Codex")
    # Native terminal modes are detached. A process fallback is intentionally
    # left running so the user's Codex session is not killed with this wrapper.
    return 0


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None, cwd: str | Path | None = None) -> int:
    values = dict(env or os.environ)
    arguments = list(sys.argv[1:] if argv is None else argv)
    project_root = Path(cwd or os.getcwd()).expanduser().resolve()
    if not project_root.is_dir():
        print(f"codex-follow: project directory does not exist: {project_root}", file=sys.stderr)
        return 2
    try:
        codex = resolve_codex(values)
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"codex-follow: {exc}", file=sys.stderr)
        return 127

    # A recursive shell alias should degrade to plain Codex rather than opening
    # another sidecar forever.
    if values.get(ACTIVE_ENV) == "1":
        return _direct_codex(codex, arguments, project_root, values)

    marker = project_state_path(project_root, values)
    if sidecar_is_alive(marker):
        try:
            return _open_additional_codex(codex, arguments, project_root)
        except (OSError, ValueError) as exc:
            print(f"codex-follow: native Codex launch failed: {exc}", file=sys.stderr)
            return _direct_codex(codex, arguments, project_root, values)

    if not _claim_state(marker, project_root):
        # Another invocation won the race. It will own the TUI; open this Codex
        # in its native window and let that TUI discover the new session.
        try:
            return _open_additional_codex(codex, arguments, project_root)
        except (OSError, ValueError) as exc:
            print(f"codex-follow: native Codex launch failed: {exc}", file=sys.stderr)
            return _direct_codex(codex, arguments, project_root, values)

    child_env = dict(values)
    child_env[ACTIVE_ENV] = "1"
    command = sidecar_command(project_root, codex, arguments)
    try:
        process = subprocess.Popen(command, cwd=str(project_root), env=child_env)
        _write_state(marker, process.pid, project_root)
    except OSError as exc:
        try:
            marker.unlink()
        except OSError:
            pass
        print(f"codex-follow: sidecar could not start ({exc}); starting Codex directly", file=sys.stderr)
        return _direct_codex(codex, arguments, project_root, values)
    try:
        return int(process.wait())
    finally:
        _remove_owned_state(marker, process.pid)


if __name__ == "__main__":
    raise SystemExit(main())
