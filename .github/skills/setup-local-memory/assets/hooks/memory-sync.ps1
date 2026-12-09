param(
    [ValidateSet('pull', 'push')]
    [string]$Action = 'pull',

    [switch]$Force
)

$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Get-MemoryConfig {
    $result = @{
        memoryRepoDir       = (Join-Path $HOME '.copilot\memory-repo')
        syncIntervalMinutes = 30
    }
    $configPath = Join-Path $PSScriptRoot 'memory-config.json'
    if (Test-Path -LiteralPath $configPath) {
        try {
            $cfg = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($cfg.memoryRepoDir) { $result.memoryRepoDir = $cfg.memoryRepoDir }
            if ($null -ne $cfg.syncIntervalMinutes -and [double]$cfg.syncIntervalMinutes -ge 0) {
                $result.syncIntervalMinutes = [double]$cfg.syncIntervalMinutes
            }
        } catch {}
    }
    return $result
}

function Test-SyncDue {
    param(
        [string]$StampFile,
        [double]$IntervalMinutes
    )
    if ($IntervalMinutes -le 0) { return $true }
    if (-not (Test-Path -LiteralPath $StampFile)) { return $true }
    try {
        $rawTs = (Get-Content -LiteralPath $StampFile -Raw -Encoding UTF8).Trim()
        $lastSync = [DateTimeOffset]::Parse($rawTs, [System.Globalization.CultureInfo]::InvariantCulture)
        $elapsedMinutes = ([DateTimeOffset]::UtcNow - $lastSync).TotalMinutes
        return ($elapsedMinutes -ge $IntervalMinutes)
    } catch {
        return $true
    }
}

function Write-SyncStamp {
    param([string]$StampFile)
    $nowUtc = [DateTimeOffset]::UtcNow.ToString('o', [System.Globalization.CultureInfo]::InvariantCulture)
    [System.IO.File]::WriteAllText($StampFile, $nowUtc, (New-Object System.Text.UTF8Encoding($false)))
}

$lockPath = $null
$lockAcquired = $false

try {
    # Drain stdin if invoked as a Copilot hook
    try {
        if ([Console]::IsInputRedirected) {
            $null = [Console]::In.ReadToEnd()
        }
    } catch {}

    $config = Get-MemoryConfig
    $memoryRepoDir = $config.memoryRepoDir
    $intervalMinutes = $config.syncIntervalMinutes
    $gitDir = Join-Path $memoryRepoDir '.git'
    if (-not (Test-Path -LiteralPath $gitDir)) {
        '{}'
        exit 0
    }

    $stampFile = Join-Path $gitDir ("memory-last-$Action.txt")
    if (-not $Force -and -not (Test-SyncDue -StampFile $stampFile -IntervalMinutes $intervalMinutes)) {
        '{}'
        exit 0
    }

    $lockPath = Join-Path $gitDir 'memory-sync.lock'
    if (Test-Path -LiteralPath $lockPath) {
        $ageSeconds = ((Get-Date) - (Get-Item -LiteralPath $lockPath).LastWriteTime).TotalSeconds
        if ($ageSeconds -lt 120) {
            '{}'
            exit 0
        }
        Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
    }

    try {
        [System.IO.File]::Open($lockPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None).Dispose()
        $lockAcquired = $true
    } catch {
        '{}'
        exit 0
    }

    $env:GIT_TERMINAL_PROMPT = '0'

    if ($Action -eq 'pull') {
        $null = & git -C $memoryRepoDir rev-parse --verify HEAD 2>$null
        if ($LASTEXITCODE -eq 0) {
            & git -C $memoryRepoDir pull --rebase --autostash --quiet 2>$null
            if ($LASTEXITCODE -eq 0) {
                Write-SyncStamp -StampFile $stampFile
            }
        }
    } elseif ($Action -eq 'push') {
        $dirty = & git -C $memoryRepoDir status --porcelain 2>$null
        $committed = $false
        if ($LASTEXITCODE -eq 0 -and $dirty) {
            & git -C $memoryRepoDir add -A 2>$null
            $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
            $hostName = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { 'windows' }
            & git -C $memoryRepoDir commit -m "chore(memory): sync from $hostName ($stamp)" --quiet 2>$null
            $committed = ($LASTEXITCODE -eq 0)
        }

        $aheadCount = 0
        $aheadRaw = & git -C $memoryRepoDir rev-list --count '@{u}..HEAD' 2>$null
        if ($LASTEXITCODE -eq 0 -and $aheadRaw) {
            [int]::TryParse($aheadRaw.Trim(), [ref]$aheadCount) | Out-Null
        }

        if ($committed -or $aheadCount -gt 0) {
            & git -C $memoryRepoDir pull --rebase --autostash --quiet 2>$null
            if ($LASTEXITCODE -eq 0) {
                & git -C $memoryRepoDir push --quiet 2>$null
                if ($LASTEXITCODE -eq 0) {
                    Write-SyncStamp -StampFile $stampFile
                }
            }
        }
    }

    '{}'
}
catch {
    '{}'
}
finally {
    if ($lockAcquired -and $lockPath -and (Test-Path -LiteralPath $lockPath)) {
        Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
    }
}
