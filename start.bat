@echo off
echo Starting GeoRisk Full-Stack FastAPI + React Server...
start "" http://127.0.0.1:8000
where python >nul 2>nul
if %errorlevel%==0 (
    python run.py
) else (
    py -3 run.py
)
pause
