@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0python;%PYTHONPATH%"
start "" pythonw.exe -m rs3_reader.mouse_motion.collect %*
