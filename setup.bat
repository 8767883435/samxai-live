@echo off
echo === Q-LENS AI setup (run once) ===
cd /d "%~dp0backend"
python -m venv .venv || (echo Python 3.10+ is required. Install it from python.org and tick "Add to PATH". & pause & exit /b 1)
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo Backend install failed. & pause & exit /b 1)
cd /d "%~dp0frontend"
call npm install || (echo Node.js 18+ is required. Install it from nodejs.org. & pause & exit /b 1)
echo.
echo Setup complete. Run start.bat to launch Q-LENS AI.
pause
