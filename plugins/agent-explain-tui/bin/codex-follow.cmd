@echo off
setlocal
if defined CODEX_FOLLOW_PYTHON (
  "%CODEX_FOLLOW_PYTHON%" "%~dp0..\codex_follow.py" %*
  exit /b %ERRORLEVEL%
)
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 "%~dp0..\codex_follow.py" %*
  exit /b %ERRORLEVEL%
)
python "%~dp0..\codex_follow.py" %*
exit /b %ERRORLEVEL%
