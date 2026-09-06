# Retro ThinkPad CLI Tool
# Usage: .\dd.ps1 <command>
#
# Commands:
#   run              - Run the local development server
#   gen              - Rebuild golden.csv and regenerate every machine reference
#   format [--check] - Format Python code under web/ and tools/ with Black
#   test             - Run the test suite using .venv
#   deploy           - Deploy to Google App Engine
#   help             - Show help

$ErrorActionPreference = "Stop"
$ScriptRoot = $PSScriptRoot

$Command = if ($args.Count -gt 0) { [string]$args[0] } else { "help" }
$ExtraArgs = if ($args.Count -gt 1) { [string[]]$args[1..($args.Count - 1)] } else { @() }

function Show-Help {
    Write-Host ""
    Write-Host "Retro ThinkPad CLI Tool" -ForegroundColor Red
    Write-Host "=======================" -ForegroundColor Red
    Write-Host ""
    Write-Host "Usage: .\dd.ps1 <command>" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Commands:" -ForegroundColor Green
    Write-Host "  run              - Run the local development server"
    Write-Host "  gen              - Rebuild golden.csv and regenerate every machine reference from the PDFs"
    Write-Host "  format [--check] - Format (or check) Python files under web/ and tools/ with Black"
    Write-Host "  test             - Run the test suite using .venv"
    Write-Host "  deploy           - Deploy to Google App Engine"
    Write-Host "  help             - Show this help message"
    Write-Host ""
}

function Assert-NoExtraArgs {
    param(
        [string]$Cmd,
        [string[]]$ArgsList = @()
    )
    if ($ArgsList.Count -gt 0) {
        Write-Host "Error: '$Cmd' does not accept extra arguments: $($ArgsList -join ' ')" -ForegroundColor Red
        Show-Help
        exit 1
    }
}

function Invoke-Deploy {
    param([string[]]$ArgsList = @())
    Assert-NoExtraArgs "deploy" $ArgsList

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
        # Hard-pinned: this repo is the oldthinkpad project. Never deploy
        # anywhere else, even if `gcloud config set project ...` points at
        # another project on this machine.
        $TARGET_PROJECT = "oldthinkpad"

        # Verify the target project actually exists and is accessible to the
        # active gcloud account. Without this check, `gcloud app deploy
        # --project=...` will fail with a confusing error and the operator
        # may not notice the deploy never happened.
        $describe = gcloud projects describe $TARGET_PROJECT --format="value(projectId)" 2>&1
        if ($LASTEXITCODE -ne 0 -or $describe -ne $TARGET_PROJECT) {
            Write-Host "[FAIL] Target project '$TARGET_PROJECT' is not accessible to the active gcloud account." -ForegroundColor Red
            Write-Host "       gcloud said: $describe" -ForegroundColor DarkGray
            Write-Host "       Run 'gcloud auth login' and ensure you have access to the $TARGET_PROJECT project." -ForegroundColor Yellow
            exit 1
        }

        $current = (gcloud config get-value project 2>$null).Trim()
        if ($current -ne $TARGET_PROJECT) {
            Write-Host "Note: gcloud active project is '$current'; this deploy will use '--project=$TARGET_PROJECT' regardless." -ForegroundColor Yellow
        }

        Write-Host "Running: gcloud app deploy app.yaml --project $TARGET_PROJECT" -ForegroundColor Green
        & gcloud app deploy app.yaml --project $TARGET_PROJECT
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
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Error: failed to create .venv." -ForegroundColor Red
            exit $LASTEXITCODE
        }
        $venvPath = Join-Path $ScriptRoot ".venv"

        $python = Join-Path $venvPath "Scripts\python.exe"
        $reqFile = Join-Path $ScriptRoot "web\requirements.txt"
        if (Test-Path $reqFile) {
            Write-Host "Installing requirements..." -ForegroundColor Yellow
            & $python -m pip install -r $reqFile
            if ($LASTEXITCODE -ne 0) {
                Write-Host "Error: failed to install requirements." -ForegroundColor Red
                exit $LASTEXITCODE
            }
        }
    }

    return $venvPath
}

function Test-VenvModule {
    param(
        [string]$Python,
        [string]$ModuleName
    )
    & $Python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$ModuleName') else 1)"
    return ($LASTEXITCODE -eq 0)
}

function Assert-PortFree([int]$Port) {
    # Windows lets a second server bind a port that is already listening, and requests can keep
    # going to the old one, so a forgotten server would quietly answer in place of this one.
    $owners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -eq 0) { return }
    Write-Host "Error: port $Port is already in use. Stop the server holding it, then run again:" -ForegroundColor Red
    foreach ($id in $owners) {
        $holders = @(Get-CimInstance Win32_Process -Filter "ProcessId=$id")
        if ($holders.Count -eq 0) {
            # The owner has exited; a process it started inherited the socket and still serves.
            $holders = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$id")
        }
        foreach ($process in $holders) {
            Write-Host "  PID $($process.ProcessId): $($process.CommandLine)" -ForegroundColor Yellow
        }
    }
    exit 1
}

function Invoke-Run {
    param([string[]]$ArgsList = @())
    Assert-NoExtraArgs "run" $ArgsList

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
    Assert-PortFree $port

    Write-Host "Starting server at $url" -ForegroundColor Green
    Write-Host "Press Ctrl+C to stop" -ForegroundColor Gray
    Write-Host ""

    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process $using:url } | Out-Null

    python (Join-Path $ScriptRoot "web\main.py")
}

function Invoke-Gen {
    param([string[]]$ArgsList = @())
    Assert-NoExtraArgs "gen" $ArgsList

    $python = Join-Path $ScriptRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $python)) {
        Write-Host "Error: set up the development environment as described in docs\service-references.md first." -ForegroundColor Red
        exit 1
    }
    Push-Location $ScriptRoot
    try {
        foreach ($stage in @("tools.build_golden", "tools.partsgen")) {
            & $python -m $stage
            if ($LASTEXITCODE -ne 0) {
                Write-Host "Error: parts regeneration failed at $stage (exit code $LASTEXITCODE)." -ForegroundColor Red
                exit $LASTEXITCODE
            }
        }
    }
    finally {
        Pop-Location
    }
}

function Invoke-Format {
    param([string[]]$ArgsList = @())

    $check = $false
    foreach ($arg in $ArgsList) {
        if ($arg -eq "--check" -and -not $check) {
            $check = $true
        } else {
            Write-Host "Error: unexpected argument for 'format': $arg" -ForegroundColor Red
            Write-Host "Usage: .\dd.ps1 format [--check]" -ForegroundColor Yellow
            exit 1
        }
    }

    $venvPath = Ensure-Venv
    $python = Join-Path $venvPath "Scripts\python.exe"

    if (-not (Test-VenvModule $python "black")) {
        Write-Host "Installing black into .venv..." -ForegroundColor Yellow
        & $python -m pip install black
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Error: failed to install black into .venv." -ForegroundColor Red
            exit $LASTEXITCODE
        }
    }

    $blackArgs = @("-m", "black")
    if ($check) {
        $blackArgs += "--check"
    }
    $blackArgs += @(
        (Join-Path $ScriptRoot "web"),
        (Join-Path $ScriptRoot "tools")
    )

    Push-Location $ScriptRoot
    try {
        & $python @blackArgs
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}

function Invoke-Test {
    param([string[]]$ArgsList = @())
    Assert-NoExtraArgs "test" $ArgsList

    $venvPath = Ensure-Venv
    $python = Join-Path $venvPath "Scripts\python.exe"

    Push-Location $ScriptRoot
    try {
        if (Test-VenvModule $python "pytest") {
            & $python -m pytest (Join-Path $ScriptRoot "web\tests")
        } else {
            & $python -m unittest discover -s web\tests -t .
        }
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}

# Main
switch ($Command) {
    "gen"    { Invoke-Gen $ExtraArgs }
    "run"    { Invoke-Run $ExtraArgs }
    "format" { Invoke-Format $ExtraArgs }
    "test"   { Invoke-Test $ExtraArgs }
    "deploy" { Invoke-Deploy $ExtraArgs }
    "help"   {
        Assert-NoExtraArgs "help" $ExtraArgs
        Show-Help
    }
    default  {
        Write-Host "Error: unknown command '$Command'." -ForegroundColor Red
        Show-Help
        exit 1
    }
}
