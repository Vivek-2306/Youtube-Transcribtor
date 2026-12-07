# Runs the whole app (API and built UI) at http://localhost:8765 (change with -Port)
param([switch]$Demo, [int]$Port = 8765)
Set-Location "$PSScriptRoot\backend"
if ($Demo) { $env:LLM_PROVIDER = 'demo' }
try {
    .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
} finally {
    if ($Demo) { Remove-Item Env:\LLM_PROVIDER }
}
