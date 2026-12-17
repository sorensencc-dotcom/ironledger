<#
.SYNOPSIS
    IronLedger Email Receipt Sweep & Ingestion Runner.
.DESCRIPTION
    Automates:
    1. Sweeping new receipt emails from Gmail via IMAP into inbox/receipts/ and tagging with 'IronLedger-Processed'.
    2. Ingesting saved .eml receipts into itemized_orders and creating split proposals in ironledger.db.
#>
[CmdletBinding()]
param(
    [string]$DbPath = "ironledger.db",
    [string]$ReceiptsDir = "inbox/receipts",
    [string]$AddLabel = "IronLedger/Processed",
    [string]$RemoveLabel = ""
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir

Set-Location $RepoRoot

$MutexCreated = $false
$RunMutex = [System.Threading.Mutex]::new($false, "Local\IronLedger-Receipt-Sync", [ref]$MutexCreated)
$LockAcquired = $false
try {
    $LockAcquired = $RunMutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
    $LockAcquired = $true
}
if (-not $LockAcquired) {
    Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Another IronLedger Receipt Sync instance is already running; skipping." -ForegroundColor Yellow
    $RunMutex.Dispose()
    exit 0
}

try {
    $PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $PythonExe)) {
        $PythonExe = "python"
    }

    # Load .env if present and variables are not already set
    $EnvFile = Join-Path $RepoRoot ".env"
    if (Test-Path $EnvFile) {
        Get-Content $EnvFile | ForEach-Object {
            $line = $_.Trim()
            if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
                $parts = $line.Split("=", 2)
                $k = $parts[0].Trim()
                $v = $parts[1].Trim()
                if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
                    if ($v.Length -ge 2) {
                        $v = $v.Substring(1, $v.Length - 2)
                    }
                }
                if (-not [System.Environment]::GetEnvironmentVariable($k)) {
                    [System.Environment]::SetEnvironmentVariable($k, $v, "Process")
                }
            }
        }
    }

    Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Starting IronLedger Receipt Sweep & Ingestion..." -ForegroundColor Cyan

    # 1. Sweep new receipts from Gmail
    $SweepArgs = @("scripts/sweep_receipts.py", "--out-dir", $ReceiptsDir)
    if ($AddLabel) {
        $SweepArgs += @("--add-label", $AddLabel)
    }
    if ($RemoveLabel) {
        $SweepArgs += @("--remove-label", $RemoveLabel)
    }

    Write-Host "Step 1: Sweeping receipts from Gmail..." -ForegroundColor Cyan
    & $PythonExe $SweepArgs
    $SweepExitCode = $LASTEXITCODE

    if ($SweepExitCode -ne 0) {
        Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Receipt sweep failed with code $SweepExitCode (continuing to local ingestion; will exit $SweepExitCode)." -ForegroundColor Red
    }

    # 2. Ingest into IronLedger SQLite database
    Write-Host "Step 2: Ingesting receipts into IronLedger..." -ForegroundColor Cyan
    $UseContainerDb = ($DbPath -eq "ironledger.db")
    if ($UseContainerDb) {
        $ContainerRunning = (& docker inspect -f "{{.State.Running}}" ironledger-workbench 2>$null)
        if ($LASTEXITCODE -ne 0 -or ($ContainerRunning -ne "true")) {
            Write-Error "ironledger-workbench container is not running; cannot ingest into /var/lib/ironledger/ironledger.db."
            exit 1
        }
    }
    # Default scheduled writes use the same native-volume database as the workbench.
    if ($DbPath -eq "ironledger.db") {
        & docker exec --workdir /data ironledger-workbench python scripts/ingest_receipts.py --receipts-dir $ReceiptsDir --db /var/lib/ironledger/ironledger.db
    } else {
        & $PythonExe scripts/ingest_receipts.py --receipts-dir $ReceiptsDir --db $DbPath
    }
    $IngestExitCode = $LASTEXITCODE

    $FinalExitCode = if ($SweepExitCode -ne 0) { $SweepExitCode } else { $IngestExitCode }
    if ($FinalExitCode -eq 0) {
        Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Receipt sweep & ingestion completed successfully." -ForegroundColor Green
    } else {
        Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Receipt sweep & ingestion finished with code $FinalExitCode (sweep=$SweepExitCode, ingest=$IngestExitCode)." -ForegroundColor Yellow
    }

    exit $FinalExitCode
} finally {
    if ($LockAcquired) {
        $RunMutex.ReleaseMutex()
    }
    $RunMutex.Dispose()
}
