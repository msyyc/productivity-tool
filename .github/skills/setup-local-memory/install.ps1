[CmdletBinding()]
param(
    [ValidateSet('Install', 'Status', 'Uninstall')]
    [string]$Action = 'Install',

    [string]$Repo = 'msyyc/my-auto-copilot-memory',

    [int]$SyncIntervalMinutes = 30,

    [string]$CopilotHome = (Join-Path $HOME '.copilot'),

    [switch]$NoCreateRepo,

    [switch]$WhatIf
)

$ErrorActionPreference = 'Stop'

$SkillRoot = $PSScriptRoot
$AssetsHooksDir = Join-Path $SkillRoot 'assets\hooks'
$AssetsSkillDir = Join-Path $SkillRoot 'assets\skills\memory'

$HooksDir = Join-Path $CopilotHome 'hooks'
$SkillDir = Join-Path $CopilotHome 'skills\memory'
$MemoryRepoDir = Join-Path $CopilotHome 'memory-repo'
$ConfigFile = Join-Path $HooksDir 'memory-config.json'

$HookFiles = @('memory.json', 'memory-recall.ps1', 'memory-save.ps1', 'memory-sync.ps1')

function Write-Step {
    param([string]$Message)
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "  [OK] $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "  [WARN] $Message" -ForegroundColor Yellow
}

function Test-Prerequisites {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw 'git is required but was not found on PATH.'
    }
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
        throw 'GitHub CLI (gh) is required but was not found on PATH.'
    }
    & gh auth status *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'GitHub CLI is not authenticated. Run "gh auth login" first.'
    }
}

function Ensure-MemoryRepo {
    Write-Step "Ensuring private memory repository '$Repo' at '$MemoryRepoDir'"

    if (Test-Path -LiteralPath (Join-Path $MemoryRepoDir '.git')) {
        if ($WhatIf) {
            Write-Host "  [WhatIf] Would pull latest changes in $MemoryRepoDir"
            return
        }
        $env:GIT_TERMINAL_PROMPT = '0'
        $hasCommits = (& git -C $MemoryRepoDir rev-parse --verify HEAD 2>$null)
        if ($LASTEXITCODE -eq 0) {
            & git -C $MemoryRepoDir pull --rebase --autostash --quiet 2>$null
            if ($LASTEXITCODE -eq 0) {
                Write-Ok "Pulled latest changes in $MemoryRepoDir"
            } else {
                Write-Warn "Could not pull from remote in $MemoryRepoDir (continuing with local state)."
            }
        }
        return
    }

    if (Test-Path -LiteralPath $MemoryRepoDir) {
        throw "Directory '$MemoryRepoDir' exists but is not a Git repository. Move or remove it first."
    }

    $repoExists = $false
    $repoJson = & gh repo view $Repo --json name,isPrivate,url 2>$null
    if ($LASTEXITCODE -eq 0 -and $repoJson) {
        $repoInfo = $repoJson | ConvertFrom-Json
        if (-not $repoInfo.isPrivate) {
            throw "Refusing to use public repository '$Repo' for personal memory. Use a private repository."
        }
        $repoExists = $true
        Write-Ok "Found existing private repository: $($repoInfo.url)"
    }

    if (-not $repoExists) {
        if ($NoCreateRepo) {
            throw "Repository '$Repo' does not exist and -NoCreateRepo was specified."
        }
        if ($WhatIf) {
            Write-Host "  [WhatIf] Would create private GitHub repository '$Repo' and clone to $MemoryRepoDir"
            return
        }
        Write-Step "Creating private GitHub repository '$Repo'"
        & gh repo create $Repo --private --description 'Personal local Markdown memory synced across machines for GitHub Copilot' | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create private repository '$Repo'."
        }
        Write-Ok "Created private repository '$Repo'"
    }

    if ($WhatIf) {
        Write-Host "  [WhatIf] Would clone '$Repo' to $MemoryRepoDir"
        return
    }

    New-Item -ItemType Directory -Force -Path $CopilotHome | Out-Null
    & gh repo clone $Repo $MemoryRepoDir -- --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to clone '$Repo' into '$MemoryRepoDir'."
    }
    Write-Ok "Cloned '$Repo' into $MemoryRepoDir"
}

function Initialize-MemoryRepoStructure {
    $globalDir = Join-Path $MemoryRepoDir 'notes\global'
    $reposDir = Join-Path $MemoryRepoDir 'notes\repos'
    $readmePath = Join-Path $MemoryRepoDir 'README.md'
    $gitignorePath = Join-Path $MemoryRepoDir '.gitignore'

    if ($WhatIf) {
        Write-Host "  [WhatIf] Would ensure notes/global, notes/repos, README.md, and initial commit in $MemoryRepoDir"
        return
    }

    New-Item -ItemType Directory -Force -Path $globalDir, $reposDir | Out-Null

    $createdFiles = $false
    if (-not (Test-Path -LiteralPath (Join-Path $globalDir '.gitkeep'))) {
        Set-Content -LiteralPath (Join-Path $globalDir '.gitkeep') -Value '' -Encoding UTF8 -NoNewline
        $createdFiles = $true
    }
    if (-not (Test-Path -LiteralPath (Join-Path $reposDir '.gitkeep'))) {
        Set-Content -LiteralPath (Join-Path $reposDir '.gitkeep') -Value '' -Encoding UTF8 -NoNewline
        $createdFiles = $true
    }
    if (-not (Test-Path -LiteralPath $readmePath)) {
        $readme = @"
# Personal Copilot Memory

Private Markdown notes synced across machines by the global Copilot memory hooks.

- ``notes/global/``: Cross-repository workflow notes and preferences.
- ``notes/repos/<repo-name>/``: Repository-specific notes.

Do not store secrets, tokens, credentials, or sensitive personal data.
"@
        [System.IO.File]::WriteAllText($readmePath, $readme, (New-Object System.Text.UTF8Encoding($false)))
        $createdFiles = $true
    }
    if (-not (Test-Path -LiteralPath $gitignorePath)) {
        [System.IO.File]::WriteAllText($gitignorePath, "*.tmp`n*.bak`n", (New-Object System.Text.UTF8Encoding($false)))
        $createdFiles = $true
    }

    $hasCommits = (& git -C $MemoryRepoDir rev-parse --verify HEAD 2>$null)
    $isEmptyRepo = ($LASTEXITCODE -ne 0)
    if ($isEmptyRepo -or $createdFiles) {
        $status = & git -C $MemoryRepoDir status --porcelain
        if ($status) {
            & git -C $MemoryRepoDir add -A
            & git -C $MemoryRepoDir commit -m 'chore(memory): initialize memory repository structure' --quiet
            if ($LASTEXITCODE -eq 0) {
                $branch = (& git -C $MemoryRepoDir branch --show-current).Trim()
                if (-not $branch) { $branch = 'main' }
                & git -C $MemoryRepoDir push -u origin $branch --quiet
                if ($LASTEXITCODE -eq 0) {
                    Write-Ok "Initialized and pushed memory repository structure ($branch)"
                } else {
                    Write-Warn 'Committed initial structure locally, but git push failed.'
                }
            }
        }
    }
}

function Install-HooksAndSkill {
    Write-Step "Installing global hooks to '$HooksDir' and runtime skill to '$SkillDir'"

    if ($WhatIf) {
        Write-Host "  [WhatIf] Would copy $($HookFiles -join ', ') to $HooksDir"
        Write-Host "  [WhatIf] Would write $ConfigFile"
        Write-Host "  [WhatIf] Would copy SKILL.md to $SkillDir"
        return
    }

    New-Item -ItemType Directory -Force -Path $HooksDir, $SkillDir | Out-Null

    foreach ($file in $HookFiles) {
        Copy-Item -LiteralPath (Join-Path $AssetsHooksDir $file) -Destination (Join-Path $HooksDir $file) -Force
    }

    $configObj = [ordered]@{
        repo                = $Repo
        memoryRepoDir       = $MemoryRepoDir
        syncIntervalMinutes = $SyncIntervalMinutes
    }
    $configJson = ($configObj | ConvertTo-Json -Depth 4) + "`n"
    [System.IO.File]::WriteAllText($ConfigFile, $configJson, (New-Object System.Text.UTF8Encoding($false)))

    Copy-Item -LiteralPath (Join-Path $AssetsSkillDir 'SKILL.md') -Destination (Join-Path $SkillDir 'SKILL.md') -Force

    Write-Ok "Installed hooks in $HooksDir"
    Write-Ok "Installed runtime skill in $SkillDir"
}

function Invoke-SelfCheck {
    Write-Step 'Running local self-checks'

    # 1. Validate memory.json
    $hookJsonPath = Join-Path $HooksDir 'memory.json'
    $parsedHooks = Get-Content -LiteralPath $hookJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($eventName in @('sessionStart', 'userPromptTransformed', 'agentStop', 'sessionEnd')) {
        if (-not $parsedHooks.hooks.$eventName) {
            throw "Missing hook event '$eventName' in $hookJsonPath"
        }
    }
    Write-Ok 'memory.json is valid and registers all 4 lifecycle hooks'

    # 2. Dry-run memory-recall.ps1
    $recallInput = @{ cwd = (Get-Location).Path; transformedPrompt = 'test prompt' } | ConvertTo-Json -Compress
    $recallOut = $recallInput | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $HooksDir 'memory-recall.ps1')
    $null = $recallOut | ConvertFrom-Json
    Write-Ok 'memory-recall.ps1 returned valid JSON'

    # 3. Dry-run memory-save.ps1 (pass 1 should block, pass 2 should return {})
    $savePass1Input = @{ cwd = (Get-Location).Path; stop_hook_active = $false } | ConvertTo-Json -Compress
    $savePass1Out = ($savePass1Input | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $HooksDir 'memory-save.ps1')) | ConvertFrom-Json
    if ($savePass1Out.decision -ne 'block') {
        throw "Expected memory-save.ps1 pass 1 decision='block', got '$($savePass1Out.decision)'"
    }
    $savePass2Input = @{ cwd = (Get-Location).Path; stop_hook_active = $true } | ConvertTo-Json -Compress
    $savePass2Out = ($savePass2Input | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $HooksDir 'memory-save.ps1')) | ConvertFrom-Json
    if ($savePass2Out.decision) {
        throw "Expected memory-save.ps1 pass 2 to return empty JSON, got decision='$($savePass2Out.decision)'"
    }
    Write-Ok 'memory-save.ps1 passed pass-1 (block) and pass-2 (allow) checks'

    # 4. Dry-run memory-sync.ps1 pull (forced so self-check verifies remote access)
    $syncInput = @{ cwd = (Get-Location).Path } | ConvertTo-Json -Compress
    $syncOut = $syncInput | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $HooksDir 'memory-sync.ps1') -Action pull -Force
    $null = $syncOut | ConvertFrom-Json
    Write-Ok 'memory-sync.ps1 pull check passed'
}

function Show-Status {
    Write-Step 'Local Memory Status'

    foreach ($file in $HookFiles) {
        $dest = Join-Path $HooksDir $file
        $src = Join-Path $AssetsHooksDir $file
        if (Test-Path -LiteralPath $dest) {
            $same = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash
            if ($same) {
                Write-Ok "Hook $file (installed, up to date)"
            } else {
                Write-Warn "Hook $file (installed, differs from skill assets)"
            }
        } else {
            Write-Warn "Hook $file (missing)"
        }
    }

    if (Test-Path -LiteralPath $ConfigFile) {
        $cfg = Get-Content -LiteralPath $ConfigFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $interval = if ($null -ne $cfg.syncIntervalMinutes) { $cfg.syncIntervalMinutes } else { 30 }
        Write-Ok "Config: repo=$($cfg.repo), dir=$($cfg.memoryRepoDir), syncIntervalMinutes=$interval"
    } else {
        Write-Warn "Config file missing ($ConfigFile)"
    }

    $destSkill = Join-Path $SkillDir 'SKILL.md'
    $srcSkill = Join-Path $AssetsSkillDir 'SKILL.md'
    if (Test-Path -LiteralPath $destSkill) {
        $sameSkill = (Get-FileHash -LiteralPath $destSkill -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $srcSkill -Algorithm SHA256).Hash
        if ($sameSkill) {
            Write-Ok 'Runtime skill memory/SKILL.md (installed, up to date)'
        } else {
            Write-Warn 'Runtime skill memory/SKILL.md (installed, differs from skill assets)'
        }
    } else {
        Write-Warn 'Runtime skill memory/SKILL.md (missing)'
    }

    if (Test-Path -LiteralPath (Join-Path $MemoryRepoDir '.git')) {
        $remoteUrl = (& git -C $MemoryRepoDir remote get-url origin 2>$null)
        $dirty = (& git -C $MemoryRepoDir status --porcelain 2>$null)
        $globalCount = (Get-ChildItem -LiteralPath (Join-Path $MemoryRepoDir 'notes\global') -Filter '*.md' -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike '*.conflict-*.md' } | Measure-Object).Count
        $repoCount = (Get-ChildItem -LiteralPath (Join-Path $MemoryRepoDir 'notes\repos') -Filter '*.md' -File -Recurse -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike '*.conflict-*.md' } | Measure-Object).Count
        $conflictCount = (Get-ChildItem -LiteralPath (Join-Path $MemoryRepoDir 'notes') -Filter '*.conflict-*.md' -File -Recurse -ErrorAction SilentlyContinue | Measure-Object).Count
        Write-Ok "Memory repo: $MemoryRepoDir (origin: $remoteUrl)"
        Write-Ok "Notes: $globalCount global, $repoCount repo-specific"
        if ($conflictCount -gt 0) {
            Write-Warn "Pending conflict copies awaiting automatic merge: $conflictCount"
        }
        if ($dirty) {
            Write-Warn 'Memory repo has uncommitted local changes.'
        } else {
            Write-Ok 'Memory repo working tree is clean'
        }
        foreach ($kind in @('pull', 'push')) {
            $stampPath = Join-Path $MemoryRepoDir ".git\memory-last-$kind.txt"
            if (Test-Path -LiteralPath $stampPath) {
                $rawTs = (Get-Content -LiteralPath $stampPath -Raw -Encoding UTF8).Trim()
                Write-Ok "Last ${kind}: $rawTs"
            } else {
                Write-Ok "Last ${kind}: never"
            }
        }
    } else {
        Write-Warn "Memory repo not found at $MemoryRepoDir"
    }
}

function Uninstall-HooksAndSkill {
    Write-Step 'Uninstalling global memory hooks and runtime skill'

    $toRemove = ($HookFiles + 'memory-config.json') | ForEach-Object { Join-Path $HooksDir $_ }
    foreach ($path in $toRemove) {
        if (Test-Path -LiteralPath $path) {
            if ($WhatIf) {
                Write-Host "  [WhatIf] Would remove $path"
            } else {
                Remove-Item -LiteralPath $path -Force
                Write-Ok "Removed $path"
            }
        }
    }

    if (Test-Path -LiteralPath $SkillDir) {
        if ($WhatIf) {
            Write-Host "  [WhatIf] Would remove $SkillDir"
        } else {
            Remove-Item -LiteralPath $SkillDir -Recurse -Force
            Write-Ok "Removed $SkillDir"
        }
    }

    Write-Host "Note: '$MemoryRepoDir' was preserved so your notes remain safe." -ForegroundColor Gray
}

switch ($Action) {
    'Install' {
        Test-Prerequisites
        Ensure-MemoryRepo
        Initialize-MemoryRepoStructure
        Install-HooksAndSkill
        if (-not $WhatIf) {
            Invoke-SelfCheck
            Write-Host ''
            Write-Host 'Done! Restart Copilot CLI / Copilot App and run /env to verify the memory hooks and skill are loaded.' -ForegroundColor Green
        }
    }
    'Status' {
        Show-Status
    }
    'Uninstall' {
        Uninstall-HooksAndSkill
    }
}
