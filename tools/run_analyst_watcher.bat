@echo off
REM Decoupled, read-only Post-Trade Analyst watcher — launch alongside run_copilot.bat.
REM Separate process: never touches the engine's execution path; polls the trade log and
REM runs the read-only Analyst on each new close + a once-daily heartbeat.
cd /d "%~dp0.."
python tools\analyst_watcher.py %*
