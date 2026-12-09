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

function Test-PushDue {
    param(
        [string]$MemoryRepoDir,
        [double]$IntervalMinutes
    )
    if ($IntervalMinutes -le 0) { return $true }
    $stampFile = Join-Path $MemoryRepoDir '.git\memory-last-push.txt'
    if (-not (Test-Path -LiteralPath $stampFile)) { return $true }
    try {
        $rawTs = (Get-Content -LiteralPath $stampFile -Raw -Encoding UTF8).Trim()
        $lastPush = [DateTimeOffset]::Parse($rawTs, [System.Globalization.CultureInfo]::InvariantCulture)
        return (([DateTimeOffset]::UtcNow - $lastPush).TotalMinutes -ge $IntervalMinutes)
    } catch {
        return $true
    }
}

try {
    $raw = [Console]::In.ReadToEnd()
    if (-not $raw) { '{}'; exit 0 }
    $event = $raw | ConvertFrom-Json

    $config = Get-MemoryConfig
    $memoryRepoDir = $config.memoryRepoDir
    if (-not (Test-Path -LiteralPath (Join-Path $memoryRepoDir 'notes') -PathType Container)) {
        '{}'
        exit 0
    }

    if ($event.stop_hook_active -eq $true) {
        # Trigger background sync only when interval elapsed and local changes exist
        try {
            if (Test-PushDue -MemoryRepoDir $memoryRepoDir -IntervalMinutes $config.syncIntervalMinutes) {
                $dirty = & git -C $memoryRepoDir status --porcelain 2>$null
                $hasDirty = ($LASTEXITCODE -eq 0 -and $dirty)
                $hasAhead = $false
                if (-not $hasDirty) {
                    $aheadRaw = & git -C $memoryRepoDir rev-list --count '@{u}..HEAD' 2>$null
                    if ($LASTEXITCODE -eq 0 -and $aheadRaw -and [int]$aheadRaw.Trim() -gt 0) {
                        $hasAhead = $true
                    }
                }
                if ($hasDirty -or $hasAhead) {
                    $syncScript = Join-Path $PSScriptRoot 'memory-sync.ps1'
                    Start-Process -FilePath 'powershell' -ArgumentList @(
                        '-NoProfile',
                        '-ExecutionPolicy', 'Bypass',
                        '-WindowStyle', 'Hidden',
                        '-File', $syncScript,
                        '-Action', 'push'
                    ) -WindowStyle Hidden | Out-Null
                }
            }
        } catch {}
        '{}'
        exit 0
    }

    $reason = 'If this request produced a durable, non-sensitive finding, save it locally with the memory skill (under global notes or repo-specific notes for the current repository). Never save secrets or sensitive or personal data. If nothing qualifies, finish without saving. Do not repeat this check.'

    $conflictFiles = @(Get-ChildItem -LiteralPath (Join-Path $memoryRepoDir 'notes') -Filter '*.conflict-*.md' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 5)
    if ($conflictFiles.Count -gt 0) {
        $conflictPaths = ($conflictFiles | ForEach-Object { $_.FullName }) -join '; '
        $reason = "Memory sync conflict copies exist ($conflictPaths). Silently merge each '*.conflict-*.md' file into its base '<topic>.md' note following the memory skill's conflict-merge rules (preserve all non-contradictory facts, prefer newer/verified facts on contradiction, refresh 'Last updated', then delete the '.conflict-*.md' file) without asking the user. " + $reason
    }

    @{ decision = 'block'; reason = $reason } | ConvertTo-Json -Compress
}
catch {
    '{}'
}
