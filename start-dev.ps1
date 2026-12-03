$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendScript = Join-Path $root "backend\run.ps1"

Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-File", $backendScript
) -WindowStyle Hidden

Set-Location $root
Write-Host "Backend: http://127.0.0.1:8000/docs"
Write-Host "Frontend: http://127.0.0.1:3000"
npm run dev
