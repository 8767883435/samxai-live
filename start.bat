@echo off
cd /d "%~dp0frontend"
call npm run build || (echo Frontend build failed. & pause & exit /b 1)
cd /d "%~dp0backend"
call .venv\Scripts\activate
start "" http://localhost:8000
uvicorn app.main:app --host 127.0.0.1 --port 8000
