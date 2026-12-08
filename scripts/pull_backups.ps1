# Download the VM's daily database backups to this PC (see DEPLOY_ORACLE.md, section 7).
#
#   powershell -File scripts\pull_backups.ps1 -Remote opc@HOST -Key C:\path\to\key
#
# Fetches only backups not already here, checks each one's integrity before keeping it, then
# deletes all but the newest -Keep copies. Results go to pull.log in the destination; any
# failure, or a newest backup over -MaxAgeDays old, exits 1.
param(
    [Parameter(Mandatory = $true)][string]$Remote,
    [Parameter(Mandatory = $true)][string]$Key,
    [string]$Destination = 'D:\Backups\MogiTracker',
    [ValidateRange(1, 10000)][int]$Keep = 60,
    [int]$MaxAgeDays = 2
)

$ErrorActionPreference = 'Stop'
$namePattern = '^mogi-\d{4}-\d{2}-\d{2}\.db$'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
$sshOptions = @('-i', $Key, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=20')

function Get-LocalBackup {
    # ISO dates in the names sort oldest first.
    @(Get-ChildItem -LiteralPath $Destination -File | Where-Object Name -Match $namePattern | Sort-Object Name)
}

function Write-Log([string]$Text) {
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Text
    Write-Output $line
    Add-Content -LiteralPath (Join-Path $Destination 'pull.log') -Value $line -Encoding UTF8
}

New-Item -ItemType Directory -Force -Path $Destination | Out-Null
$partial = Join-Path $Destination 'download.partial'
try {
    if (-not (Test-Path -LiteralPath $python)) { throw "Python not found: $python" }

    $listing = @(& ssh @sshOptions $Remote 'ls -1 ~/backups')
    if ($LASTEXITCODE -ne 0) { throw "Could not list the VM's backups (ssh exit code $LASTEXITCODE)" }

    $have = @(Get-LocalBackup | ForEach-Object Name)
    $wanted = @($listing | Where-Object { $_ -match $namePattern } | Sort-Object)
    # Once pruning has started, don't fetch again what was already pruned.
    $missing = @($wanted | Select-Object -Last $Keep | Where-Object { $have -notcontains $_ })

    foreach ($name in $missing) {
        & scp -q @sshOptions "${Remote}:backups/$name" $partial
        if ($LASTEXITCODE -ne 0) { throw "Download of $name failed (scp exit code $LASTEXITCODE)" }

        $check = & $python -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('PRAGMA integrity_check').fetchone()[0])" $partial
        if ($LASTEXITCODE -ne 0 -or "$check" -ne 'ok') { throw "$name failed its integrity check: $check" }

        Move-Item -LiteralPath $partial -Destination (Join-Path $Destination $name)
    }

    $local = @(Get-LocalBackup)
    if ($local.Count -eq 0) { throw 'No backups found on the VM' }
    $newest = $local[-1].BaseName.Substring(5)
    $newestDate = [datetime]::ParseExact($newest, 'yyyy-MM-dd', [cultureinfo]::InvariantCulture)
    if ($newestDate -lt (Get-Date).Date.AddDays(-$MaxAgeDays)) {
        throw "The newest backup is from $newest; check the VM's backup cron job"
    }

    # Only reached when everything above worked, so a broken VM never costs a good local copy.
    $stale = @($local | Select-Object -First ([Math]::Max(0, $local.Count - $Keep)))
    $stale | Remove-Item

    Write-Log "OK downloaded $($missing.Count), removed $($stale.Count), newest $newest"
    exit 0
}
catch {
    Write-Log "FAILED $($_.Exception.Message)"
    exit 1
}
finally {
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial }
}
