# Retro ThinkPad CLI Tool
# Usage: .\dd.ps1 <command>
#
# Commands:
#   run    - Run the local development server
#   deploy - Deploy to Google App Engine
#   help   - Show help

param(
    [Parameter(Position=0)]
    [ValidateSet("run", "deploy", "help")]
    [string]$Command = "help"
)

$ErrorActionPreference = "Stop"
$ScriptRoot = $PSScriptRoot

function Show-Help {
    Write-Host ""
    Write-Host "Retro ThinkPad CLI Tool" -ForegroundColor Red
    Write-Host "=======================" -ForegroundColor Red
    Write-Host ""
    Write-Host "Usage: .\dd.ps1 <command>" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Commands:" -ForegroundColor Green
    Write-Host "  run    - Run the local development server"
    Write-Host "  deploy - Deploy to Google App Engine"
    Write-Host "  help   - Show this help message"
    Write-Host ""
}

function Invoke-Deploy {
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "  Deploying Retro ThinkPad Site" -ForegroundColor White
    Write-Host "========================================" -ForegroundColor Red
    Write-Host ""

    $gcloud = Get-Command gcloud -ErrorAction SilentlyContinue
    if (-not $gcloud) {
        Write-Host "Error: gcloud CLI not found. Install the Google Cloud SDK and ensure 'gcloud' is on PATH." -ForegroundColor Red
        exit 1
    }

    $webDir = Join-Path $ScriptRoot "web"
    $appYaml = Join-Path $webDir "app.yaml"
    if (-not (Test-Path $appYaml)) {
        Write-Host "Error: app.yaml not found at $appYaml" -ForegroundColor Red
        exit 1
    }

    Push-Location $webDir
    try {
        $project = "oldthinkpad"
        Write-Host "Running: gcloud app deploy app.yaml --project $project" -ForegroundColor Green
        & gcloud app deploy app.yaml --project $project
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Deployment failed (exit code $LASTEXITCODE)." -ForegroundColor Red
            exit $LASTEXITCODE
        }
        Write-Host ""
        Write-Host "Deployment complete." -ForegroundColor Green
    }
    finally {
        Pop-Location
    }
}

function Get-VenvPath {
    if (Test-Path (Join-Path $ScriptRoot ".venv")) {
        return Join-Path $ScriptRoot ".venv"
    }
    return $null
}

function Ensure-Venv {
    $venvPath = Get-VenvPath

    if (-not $venvPath) {
        Write-Host "Virtual environment not found." -ForegroundColor Yellow
        Write-Host "Creating .venv..." -ForegroundColor Yellow
        python -m venv (Join-Path $ScriptRoot ".venv")
        $venvPath = Join-Path $ScriptRoot ".venv"

        $pip = Join-Path $venvPath "Scripts\pip.exe"
        $reqFile = Join-Path $ScriptRoot "web\requirements.txt"
        if (Test-Path $reqFile) {
            Write-Host "Installing requirements..." -ForegroundColor Yellow
            & $pip install -r $reqFile
        }
    }

    return $venvPath
}

function Invoke-Run {
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "  Starting Retro ThinkPad Server" -ForegroundColor White
    Write-Host "========================================" -ForegroundColor Red
    Write-Host ""

    $venvPath = Ensure-Venv

    $activateScript = Join-Path $venvPath "Scripts\Activate.ps1"
    . $activateScript

    $env:PYTHONPATH = Join-Path $ScriptRoot "web"

    $port = 8083
    $url = "http://localhost:$port"

    Write-Host "Starting server at $url" -ForegroundColor Green
    Write-Host "Press Ctrl+C to stop" -ForegroundColor Gray
    Write-Host ""

    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process $using:url } | Out-Null

    python (Join-Path $ScriptRoot "web\main.py")
}

# Main
switch ($Command) {
    "run"    { Invoke-Run }
    "deploy" { Invoke-Deploy }
    "help"   { Show-Help }
    default  { Show-Help }
}
