@echo off
rem CargoMind launcher for Windows: double-click this file.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Setting up CargoMind for the first time. This takes a minute...
  py -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo Python was not found. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Installing packages failed. Check your internet connection and try again.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
echo.
echo CargoMind is starting at http://localhost:8000
echo Your API key goes in the .env file in this folder. Close this window to stop.
echo.
start "" cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:8000"
".venv\Scripts\python.exe" -m uvicorn app.main:app --port 8000
pause
