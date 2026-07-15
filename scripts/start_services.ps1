$ErrorActionPreference = "Stop"

Write-Host "Starting backend (uvicorn)..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$PSScriptRoot\..`"; python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

Start-Sleep -Seconds 1

Write-Host "Starting telegram polling bridge..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$PSScriptRoot\..`"; python -m app.telegram_bot_polling"

Write-Host "Done. Backend + Telegram bridge started."
