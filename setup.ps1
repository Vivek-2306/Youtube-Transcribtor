# One-time local setup. Needs Python 3.12+ and Node 20+.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Invoke-Step {
    param([scriptblock]$Command)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Failed: $Command" }
}

if (-not (Test-Path backend\.venv)) { Invoke-Step { python -m venv backend\.venv } }
Invoke-Step { backend\.venv\Scripts\python -m pip install -q -r backend\requirements-dev.txt }
Invoke-Step { backend\.venv\Scripts\python -m playwright install chromium }
Invoke-Step { npm --prefix frontend install }
Invoke-Step { npm --prefix frontend run build }
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
Write-Host "`nDone. Add ANTHROPIC_API_KEY to .env, then run .\start.ps1"
