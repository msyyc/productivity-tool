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

function Invoke-Git {
    param(
        [string]$RepoDir,
        [string[]]$GitArgs
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & git -C $RepoDir @GitArgs 2>$null
        return [pscustomobject]@{
            ExitCode = $LASTEXITCODE
            Output   = $output
        }
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Invoke-PullWithConflictRecovery {
    param([string]$MemoryRepoDir)

    $gitDir = Join-Path $MemoryRepoDir '.git'
    $r = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('pull', '--rebase', '--autostash', '--quiet')
    if ($r.ExitCode -eq 0) {
        return $true
    }

    $inRebase = (Test-Path -LiteralPath (Join-Path $gitDir 'rebase-merge')) -or
                (Test-Path -LiteralPath (Join-Path $gitDir 'rebase-apply'))
    if (-not $inRebase) {
        # Likely offline or network error; keep local state untouched for next attempt
        return $false
    }

    # Abort stuck rebase cleanly and fall back to merge + conflict-copy preservation
    $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('rebase', '--abort')

    $dirtyRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('status', '--porcelain')
    if ($dirtyRes.ExitCode -eq 0 -and $dirtyRes.Output) {
        $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('add', '-A')
        $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('commit', '-m', 'chore(memory): snapshot local changes before conflict recovery', '--quiet')
    }

    $fetchRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('fetch', 'origin', '--quiet')
    if ($fetchRes.ExitCode -ne 0) { return $false }

    $mergeRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('merge', '--no-edit', '@{u}', '--quiet')
    if ($mergeRes.ExitCode -eq 0) {
        return $true
    }

    $inMerge = Test-Path -LiteralPath (Join-Path $gitDir 'MERGE_HEAD')
    if (-not $inMerge) {
        return $false
    }

    $diffRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('diff', '--name-only', '--diff-filter=U')
    $conflicts = @($diffRes.Output | Where-Object { $_ -and $_.Trim() })
    if (-not $conflicts) {
        $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('merge', '--abort')
        return $false
    }

    $rawHost = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { 'windows' }
    $safeHost = ($rawHost.ToLowerInvariant() -replace '[^a-z0-9-]+', '-').Trim('-')
    if (-not $safeHost) { $safeHost = 'local' }
    $stampTag = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss', [System.Globalization.CultureInfo]::InvariantCulture)

    foreach ($relPath in $conflicts) {
        $relNorm = $relPath.Trim()
        $fullPath = Join-Path $MemoryRepoDir ($relNorm -replace '/', '\')

        $oursOk = $false
        $oursRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('checkout', '--ours', '--', $relNorm)
        if ($oursRes.ExitCode -eq 0 -and (Test-Path -LiteralPath $fullPath)) {
            $oursOk = $true
            if ($relNorm -like 'notes/*.md' -and $relNorm -notlike '*.conflict-*.md') {
                $dir = Split-Path -Path $fullPath -Parent
                $base = [System.IO.Path]::GetFileNameWithoutExtension($fullPath)
                $conflictFullPath = Join-Path $dir "$base.conflict-$safeHost-$stampTag.md"
                Copy-Item -LiteralPath $fullPath -Destination $conflictFullPath -Force
                $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('add', '--', $conflictFullPath)
            }
        }

        $theirsRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('checkout', '--theirs', '--', $relNorm)
        if ($theirsRes.ExitCode -eq 0 -and (Test-Path -LiteralPath $fullPath)) {
            $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('add', '--', $relNorm)
        } elseif ($oursOk -and (Test-Path -LiteralPath $fullPath)) {
            $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('add', '--', $relNorm)
        } else {
            $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('rm', '-f', '--quiet', '--', $relNorm)
        }
    }

    $commitRes = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('commit', '--no-edit', '-m', "chore(memory): auto-recover conflict from $safeHost", '--quiet')
    if ($commitRes.ExitCode -ne 0) {
        $null = Invoke-Git -RepoDir $MemoryRepoDir -GitArgs @('merge', '--abort')
        return $false
    }
    return $true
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
        $headRes = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('rev-parse', '--verify', 'HEAD')
        if ($headRes.ExitCode -eq 0) {
            if (Invoke-PullWithConflictRecovery -MemoryRepoDir $memoryRepoDir) {
                Write-SyncStamp -StampFile $stampFile
            }
        }
    } elseif ($Action -eq 'push') {
        $dirtyRes = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('status', '--porcelain')
        $committed = $false
        if ($dirtyRes.ExitCode -eq 0 -and $dirtyRes.Output) {
            $null = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('add', '-A')
            $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
            $hostName = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { 'windows' }
            $commitRes = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('commit', '-m', "chore(memory): sync from $hostName ($stamp)", '--quiet')
            $committed = ($commitRes.ExitCode -eq 0)
        }

        $aheadCount = 0
        $aheadRes = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('rev-list', '--count', '@{u}..HEAD')
        if ($aheadRes.ExitCode -eq 0 -and $aheadRes.Output) {
            [int]::TryParse(($aheadRes.Output | Select-Object -First 1).Trim(), [ref]$aheadCount) | Out-Null
        }

        if ($committed -or $aheadCount -gt 0) {
            if (Invoke-PullWithConflictRecovery -MemoryRepoDir $memoryRepoDir) {
                $pushRes = Invoke-Git -RepoDir $memoryRepoDir -GitArgs @('push', '--quiet')
                if ($pushRes.ExitCode -eq 0) {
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
