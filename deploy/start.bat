@echo off
REM Double-click to run the agent. The pause at the end keeps the window open
REM if it crashes, so you get to read the error instead of watching it vanish.
cd /d "%~dp0.."
python -m lapbot
pause
