$ErrorActionPreference = "Stop"

$backendRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $backendRoot
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    $bundledPython = "C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1130-1169-0_26.1130.1169.0_x64__3k8sg7r9htsxt\dependencies\python\python.exe"
    if (Test-Path -LiteralPath $bundledPython) {
        & $bundledPython -m venv (Join-Path $backendRoot ".venv")
    } else {
        python -m venv (Join-Path $backendRoot ".venv")
    }
    & $python -m pip install -r (Join-Path $backendRoot "requirements.txt")
}

Set-Location $projectRoot
& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
