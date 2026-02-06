@echo off
chcp 65001 >nul
cls

:: Check if .env exists
if not exist ".env" (
    echo [WARNING] .env file not found! Copying from .env.example...
    copy .env.example .env >nul
    echo [INFO] Please edit .env file to set your API_KEY
    echo.
)

:: Run the API server
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

pause
