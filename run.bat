@echo off
REM ============================================================
REM  GOLD AI PRO v4.2 (Winter) - Streamlit dashboard launcher
REM
REM  Double-click to start the GOLD AI PRO Streamlit app and open
REM  it in your browser. Close this window (or press Ctrl+C inside
REM  it) to stop the server.
REM
REM  Requires: Python on PATH, streamlit installed
REM  (python -m pip install streamlit), and a running MetaTrader 5
REM  terminal for live data.
REM ============================================================

setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python is not on your PATH.
    echo Install Python 3 from https://www.python.org/downloads/ and
    echo tick "Add python.exe to PATH" during the installer, then retry.
    echo.
    pause
    exit /b 1
)

python -m streamlit version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Streamlit is not installed for this Python.
    echo Install it with:  python -m pip install streamlit
    echo.
    pause
    exit /b 1
)

REM Skip Streamlit's first-run "enter your email" prompt (it would hang a
REM double-clicked window). Writes an empty email once, only if missing.
if not exist "%USERPROFILE%\.streamlit" mkdir "%USERPROFILE%\.streamlit" >nul 2>&1
if not exist "%USERPROFILE%\.streamlit\credentials.toml" (
    > "%USERPROFILE%\.streamlit\credentials.toml" echo [general]
    >> "%USERPROFILE%\.streamlit\credentials.toml" echo email = ""
)

REM Free port 8501 if a previous (stale) Streamlit server is still holding it,
REM so you never end up on an auto-incremented port serving an old session.
for /f "tokens=5" %%a in ('netstat -ano ^| findstr /R /C:":8501 .*LISTENING"') do (
    echo  Freeing port 8501 ^(stopping stale PID %%a^)...
    taskkill /F /PID %%a >nul 2>&1
)

echo.
echo  GOLD AI PRO v4.2 (Winter)  -^>  http://localhost:8501
echo  (close this window or press Ctrl+C to stop)
echo.

python -m streamlit run app.py --server.port 8501

REM Keep the window open if Streamlit exits with an error so you can read
REM the traceback instead of it flashing closed.
if errorlevel 1 (
    echo.
    echo [Server exited with an error - see the messages above.]
    pause
)

endlocal
