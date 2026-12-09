param(
    [ValidateSet('pull', 'push')]
    [string]$Action = 'pull'
)

$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Get-MemoryRepoDir {
    $configPath = Join-Path $PSScriptRoot 'memory-config.json'
    if (Test-Path -LiteralPath $configPath) {
        try {
            $cfg = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($cfg.memoryRepoDir) { return $cfg.memoryRepoDir }
        } catch {}
    }
    return (Join-Path $HOME '.copilot\memory-repo')
}

$lockPath = $null
$lockAcquired = $false

try {
    # Drain stdin if invoked as a Copilot hook
    try {
        if (-not [Console]::IsInputRedirected) {
            # Not piped; skip
        } else {
            $null = [Console]::In.ReadToEnd()
        }
    } catch {}

    $memoryRepoDir = Get-MemoryRepoDir
    $gitDir = Join-Path $memoryRepoDir '.git'
    if (-not (Test-Path -LiteralPath $gitDir)) {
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
        }
    } elseif ($Action -eq 'push') {
        $dirty = & git -C $memoryRepoDir status --porcelain 2>$null
        if ($LASTEXITCODE -eq 0 -and $dirty) {
            & git -C $memoryRepoDir add -A 2>$null
            $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
            $hostName = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { 'windows' }
            & git -C $memoryRepoDir commit -m "chore(memory): sync from $hostName ($stamp)" --quiet 2>$null
            if ($LASTEXITCODE -eq 0) {
                & git -C $memoryRepoDir pull --rebase --autostash --quiet 2>$null
                & git -C $memoryRepoDir push --quiet 2>$null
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
