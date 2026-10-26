@echo off
setlocal
if defined AGENT_EXPLAIN_PYTHON goto custom_python
where py >nul 2>nul
if errorlevel 1 goto default_python
py -3 "%~dp0..\web_app.py" %*
exit /b %errorlevel%
:default_python
python "%~dp0..\web_app.py" %*
exit /b %errorlevel%
:custom_python
"%AGENT_EXPLAIN_PYTHON%" "%~dp0..\web_app.py" %*
exit /b %errorlevel%
