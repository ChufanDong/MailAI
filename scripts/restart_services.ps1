$ErrorActionPreference = "Stop"

Write-Host "Stopping existing processes..."
$uvicorn = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "uvicorn app.main:app" }
$telegram = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "app.telegram_bot_polling" }

foreach ($p in @($uvicorn + $telegram)) {
  try {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
  } catch {}
}

Start-Sleep -Seconds 1

Write-Host "Starting backend (uvicorn)..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$PSScriptRoot\..`"; python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

Start-Sleep -Seconds 1

Write-Host "Starting telegram polling bridge..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$PSScriptRoot\..`"; python -m app.telegram_bot_polling"

Write-Host "Done. Backend + Telegram bridge restarted."
