@echo off
cd /d "%~dp0"
rem Already running (for example started at logon in the background)? Just open the page.
curl -s -f -o nul -m 2 http://127.0.0.1:8765/api/app && (start "" http://127.0.0.1:8765 & exit /b)
start "" http://127.0.0.1:8765
python -m uvicorn netcheck.server:app --host 127.0.0.1 --port 8765
