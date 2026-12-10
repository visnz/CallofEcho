@echo off
rem Soundsea launcher: dev mode, auto-reload on code changes.
rem Keep this file ASCII-only: cmd parses .bat with the active codepage,
rem non-ASCII bytes get garbled. The Chinese startup banner is printed
rem by Python (soundsea/__main__.py), which writes Unicode to the
rem console directly and is immune to codepage issues.
cd /d %~dp0
.venv\Scripts\python.exe -m soundsea serve --env app.env --reload
pause
