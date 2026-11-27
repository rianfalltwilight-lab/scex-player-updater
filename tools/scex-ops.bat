@echo off
setlocal
python "%~dp0scex-ops.py" %*
exit /b %ERRORLEVEL%
