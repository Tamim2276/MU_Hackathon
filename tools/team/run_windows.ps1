<#
Start the whole stack on Windows without `make` (demo laptop).

  powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1            # normal
  powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1 -ReadOnly  # demo: audit store down -> READ-ONLY
  powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1 -Setup     # first time: venv + npm ci

Opens three windows (API :8000, worker, UI :3000) after starting Postgres in Docker.
Close a window (or Ctrl+C in it) to stop that part.
#>
param(
  [switch]$Setup,
  [switch]$ReadOnly
)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$py = Join-Path $backend ".venv\Scripts\python.exe"

if ($Setup -or -not (Test-Path $py)) {
  Write-Host "Setting up the backend venv and frontend packages..."
  Push-Location $backend
  python -m venv .venv
  & $py -m pip install -U pip
  & $py -m pip install -r requirements.lock
  & $py -m pip install -e ".[dev]" --no-deps
  Pop-Location
  Push-Location $frontend
  npm ci
  Pop-Location
}

$envLocal = Join-Path $frontend ".env.local"
if (-not (Test-Path $envLocal)) {
  Set-Content -Path $envLocal -Value "NEXT_PUBLIC_API_MOCK=0`nNEXT_PUBLIC_API_BASE=/api`nAPI_PROXY_TARGET=http://localhost:8000"
  Write-Host "Created frontend\.env.local (UI -> /api -> http://localhost:8000)"
}

Write-Host "Starting Postgres (Docker)..."
Push-Location $root
docker compose up -d postgres
Pop-Location

$fault = if ($ReadOnly) { "1" } else { "0" }
$apiCmd = "`$env:FAULT_AUDIT_STORE_DOWN='$fault'; Set-Location '$backend'; & '$py' -m uvicorn chabagan.entrypoints.api.app:create_app --factory --port 8000"
$workerCmd = "Set-Location '$backend'; & '$py' -m chabagan.entrypoints.worker"
$uiCmd = "Set-Location '$frontend'; npm run dev"

Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='API :8000'; $apiCmd"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='worker'; $workerCmd"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='UI :3000'; $uiCmd"

Write-Host ""
Write-Host "Started. Open http://localhost:3000 (API docs: http://localhost:8000/docs)"
if ($ReadOnly) { Write-Host "READ-ONLY demo mode: FAULT_AUDIT_STORE_DOWN=1 on the API" }
