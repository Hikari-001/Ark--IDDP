$ErrorActionPreference = "Stop"

$backendRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$toolsDir = Join-Path $backendRoot "tools"
New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null

$vinaPath = Join-Path $toolsDir "vina.exe"
if (-not (Test-Path -LiteralPath $vinaPath)) {
    $vinaUrl = "https://github.com/forlilab/AutoDock-Vina/releases/download/v1.2.7/vina_1.2.7_win.exe"
    Write-Host "Downloading AutoDock Vina 1.2.7..."
    Invoke-WebRequest -Uri $vinaUrl -OutFile $vinaPath
}

$p2rankDir = Join-Path $toolsDir "p2rank_2.5.1"
if (-not (Test-Path -LiteralPath $p2rankDir)) {
    $archive = Join-Path $toolsDir "p2rank.tar.gz"
    $p2rankUrl = "https://github.com/rdk/p2rank/releases/download/2.5.1/p2rank_2.5.1.tar.gz"
    Write-Host "Downloading P2Rank 2.5.1..."
    Invoke-WebRequest -Uri $p2rankUrl -OutFile $archive
    tar -xzf $archive -C $toolsDir
    [IO.File]::Delete($archive)
}

$obabel = Get-Command obabel -ErrorAction SilentlyContinue
if (-not $obabel -and -not (Test-Path -LiteralPath "D:\OpenBabel-3.1.1\obabel.exe")) {
    Write-Warning "Open Babel was not found. Install Open Babel and set OBABEL_BIN in backend\.env."
}

Write-Host "Vina: $vinaPath"
Write-Host "P2Rank: $(Join-Path $p2rankDir 'prank.bat')"
