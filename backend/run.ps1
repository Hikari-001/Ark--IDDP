$ErrorActionPreference = "Stop"

$backendRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $backendRoot
$venvRoot = Join-Path $backendRoot ".venv"
$python = Join-Path $venvRoot "Scripts\python.exe"
$requirements = Join-Path $backendRoot "requirements.txt"

$venvValid = $false
if (Test-Path -LiteralPath $python) {
    & $python -c "import sys" 2>$null
    $venvValid = $LASTEXITCODE -eq 0
}

if (-not $venvValid) {
    # Codex runtime paths are versioned and change after desktop updates.
    $candidatePythons = @(
        (Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe")
    )
    $runtimePackage = Get-AppxPackage -Name "*CodexPrimaryRuntime*" -ErrorAction SilentlyContinue |
        Sort-Object Version -Descending |
        Select-Object -First 1
    if ($runtimePackage) {
        $candidatePythons += Join-Path $runtimePackage.InstallLocation "dependencies\python\python.exe"
    }

    $basePython = $candidatePythons |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
    if (-not $basePython) {
        throw "未找到可用的 Python 3 运行时。请安装 Python 3.12 后重试。"
    }

    & $basePython -m venv --clear $venvRoot
    $venvValid = $LASTEXITCODE -eq 0
}

$dependenciesValid = $false
if ($venvValid) {
    & $python -c "import fastapi, uvicorn" 2>$null
    $dependenciesValid = $LASTEXITCODE -eq 0
}

if (-not $dependenciesValid) {
    & $python -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "后端依赖安装失败。"
    }
}

Set-Location $projectRoot
& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
