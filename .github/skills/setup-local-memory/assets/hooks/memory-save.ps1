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

try {
    $raw = [Console]::In.ReadToEnd()
    if (-not $raw) { '{}'; exit 0 }
    $event = $raw | ConvertFrom-Json

    $memoryRepoDir = Get-MemoryRepoDir
    if (-not (Test-Path -LiteralPath (Join-Path $memoryRepoDir 'notes') -PathType Container)) {
        '{}'
        exit 0
    }

    if ($event.stop_hook_active -eq $true) {
        # Trigger background sync only when local notes actually changed
        try {
            $dirty = & git -C $memoryRepoDir status --porcelain 2>$null
            if ($LASTEXITCODE -eq 0 -and $dirty) {
                $syncScript = Join-Path $PSScriptRoot 'memory-sync.ps1'
                Start-Process -FilePath 'powershell' -ArgumentList @(
                    '-NoProfile',
                    '-ExecutionPolicy', 'Bypass',
                    '-WindowStyle', 'Hidden',
                    '-File', $syncScript,
                    '-Action', 'push'
                ) -WindowStyle Hidden | Out-Null
            }
        } catch {}
        '{}'
        exit 0
    }

    $reason = 'If this request produced a durable, non-sensitive finding, save it locally with the memory skill (under global notes or repo-specific notes for the current repository). Never save secrets or sensitive or personal data. If nothing qualifies, finish without saving. Do not repeat this check.'
    @{ decision = 'block'; reason = $reason } | ConvertTo-Json -Compress
}
catch {
    '{}'
}
