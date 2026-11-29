@echo off
rem Development: backend on 8000 (auto-reload) and frontend on 5173 (hot reload).
start "Q-LENS backend" cmd /k "cd /d %~dp0backend && call .venv\Scripts\activate && uvicorn app.main:app --reload --port 8000"
start "Q-LENS frontend" cmd /k "cd /d %~dp0frontend && npm run dev"
start "" http://localhost:5173
