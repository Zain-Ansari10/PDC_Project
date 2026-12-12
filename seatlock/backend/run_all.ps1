# Start the SeatLock cluster (3 booking servers + dispatcher). Ctrl+C stops everything.
# Usage: .\run_all.ps1 [--fresh]
Set-Location -Path $PSScriptRoot
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    & $venvPython run_cluster.py @args
} else {
    python run_cluster.py @args
}
