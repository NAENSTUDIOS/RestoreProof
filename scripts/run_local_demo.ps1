<#
.SYNOPSIS
  RestoreProof Turnkey Local Windows Docker Desktop Runner (Zero AWS Calls / Zero Cloud Spend).
.DESCRIPTION
  Runs preflight, starts PostgreSQL 17 + FastAPI via Docker Compose, executes live API
  integration tests, runs graceful and forced-SIGKILL crash recovery scenarios, verifies offline
  pg_checksums against the restored cluster (`restored-db`), optionally exports a PDF Audit
  Dossier (-ExportPdf), and cleans up Docker volumes on -Cleanup.
#>
param(
    [switch]$ExportPdf,
    [switch]$Cleanup
)

$ErrorActionPreference = "Stop"

Write-Host "==> 1. Running RestoreProof Preflight & Offline Test Suite..." -ForegroundColor Cyan
py scripts/preflight.py
py scripts/structural_audit.py
py scripts/iac_policy_audit.py
py -m unittest discover -s tests -p "test_*.py" -v

Write-Host "==> 2. Starting PostgreSQL 17 + FastAPI Workload Harness (Docker Compose)..." -ForegroundColor Cyan
docker compose up -d --build --wait db api
docker compose exec -T db bash /usr/local/bin/check_restoreproof_mounts.sh

Write-Host "==> 3. Running Live API Contract Tests against Docker Compose..." -ForegroundColor Cyan
$env:RESTOREPROOF_API_URL = "http://127.0.0.1:8000"
py -m unittest tests/test_api_contract.py -v

Write-Host "==> 4. Executing Graceful-Stop & Forced-SIGKILL Crash Recovery Drills..." -ForegroundColor Cyan
py scripts/run_scenario.py graceful
py scripts/run_scenario.py crash --crash-after-seconds 3
py scripts/pg_checksums.py restored-db

if ($ExportPdf) {
    Write-Host "==> 5. Exporting Binary PDF Audit Dossier (-ExportPdf enabled)..." -ForegroundColor Cyan
    py scripts/export_pdf_report.py `
      fixtures/synthetic_scenarios/01_synthetic_pass.json `
      fixtures/synthetic_scenarios/02_synthetic_watermark_regression.json `
      fixtures/synthetic_scenarios/03_synthetic_checksum_corruption.json `
      -o artifacts/RestoreProof_Local_Audit_Dossier.pdf
}

Write-Host "==> DONE! Open the Evidence Console locally with:" -ForegroundColor Green
Write-Host "    py -m http.server 8080 --directory web" -ForegroundColor Yellow

if ($Cleanup) {
    Write-Host "==> Removing local Docker containers and volumes..." -ForegroundColor Yellow
    docker compose --profile restore --profile tools down -v
}
