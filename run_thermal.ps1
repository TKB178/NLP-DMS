# Start the Thermal web UI. The first run also sets everything up.
#
#   powershell -ExecutionPolicy Bypass -File .\run_thermal.ps1
#   powershell -ExecutionPolicy Bypass -File .\run_thermal.ps1 -Port 8700 -Db data\demo.sqlite3
#
# First run: creates .venv with Python 3.12, installs requirements.txt and the
# spaCy English model (several minutes). Later runs start Thermal straight away.
# Thermal opens in the browser at http://localhost:<Port>; Ctrl+C stops it.

param(
    [int]$Port = 8600,
    [string]$Db = ""
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$setupDone = Join-Path $PSScriptRoot ".venv\.thermal-setup-done"

function Stop-WithError([string]$message) {
    Write-Host ""
    Write-Host "ERROR: $message" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $setupDone)) {
    Write-Host "First run: setting up Thermal (this takes several minutes)..." -ForegroundColor Cyan

    if (-not (Test-Path $python)) {
        if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
            Stop-WithError "The Python launcher 'py' was not found. Install Python 3.12 from python.org, then run this script again."
        }
        & py -3.12 --version *> $null
        if ($LASTEXITCODE -ne 0) {
            Stop-WithError "Python 3.12 was not found (the pinned torch 2.4 needs it). Install Python 3.12 from python.org, then run this script again."
        }
        Write-Host "Creating the virtual environment (.venv)..."
        & py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Could not create .venv." }
    }

    Write-Host "Installing packages from requirements.txt..."
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Stop-WithError "pip install failed. Fix the error above, then run this script again." }

    Write-Host "Downloading the spaCy English model..."
    & $python -m spacy download en_core_web_sm
    if ($LASTEXITCODE -ne 0) { Stop-WithError "The spaCy model download failed. Run this script again." }

    New-Item -ItemType File -Path $setupDone -Force | Out-Null
    Write-Host "Setup finished." -ForegroundColor Green
}

$tesseractFound = (Get-Command tesseract -ErrorAction SilentlyContinue) -or
                  (Test-Path "C:\Program Files\Tesseract-OCR\tesseract.exe")
if (-not $tesseractFound) {
    Write-Host "Note: Tesseract is not installed, so images are read with EasyOCR (slower)." -ForegroundColor Yellow
    Write-Host "      For faster OCR: winget install UB-Mannheim.TesseractOCR" -ForegroundColor Yellow
}

# Open the browser once the server answers. Probe 127.0.0.1, where web_app.py
# listens: "localhost" tries IPv6 (::1) first, and on Windows that refusal
# alone takes ~2 s, so a localhost probe would always hit its timeout.
$url = "http://localhost:$Port"
$probe = "http://127.0.0.1:$Port"
Start-Job -ArgumentList $url, $probe -ScriptBlock {
    param($u, $p)
    for ($i = 0; $i -lt 180; $i++) {
        try {
            Invoke-WebRequest $p -UseBasicParsing -TimeoutSec 2 | Out-Null
            Start-Process $u
            return
        } catch {
            Start-Sleep -Seconds 1
        }
    }
} | Out-Null

Write-Host ""
Write-Host "Starting Thermal at $url (Ctrl+C to stop)..." -ForegroundColor Cyan
Write-Host "Empty archive? Click 'Load sample receipts' in the page."
Write-Host ""

$appArgs = @("web_app.py", "--port", $Port)
if ($Db) { $appArgs += @("--db", $Db) }
& $python @appArgs
