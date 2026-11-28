@echo off
setlocal
if defined RESUME_PREP_PYTHON goto custom_python
where py >nul 2>nul
if errorlevel 1 goto default_python
py -3 "%~dp0..\cli.py" %*
exit /b %errorlevel%
:default_python
python "%~dp0..\cli.py" %*
exit /b %errorlevel%
:custom_python
"%RESUME_PREP_PYTHON%" "%~dp0..\cli.py" %*
exit /b %errorlevel%
