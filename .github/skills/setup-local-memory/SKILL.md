---
name: setup-local-memory
description: Install, check, or uninstall global local Markdown memory hooks and runtime memory skill for GitHub Copilot CLI and Copilot App on Windows, auto-synced with a private GitHub repository (default msyyc/my-auto-copilot-memory). Use when the user asks to setup, install, update, check, or disable local memory on this machine.
---

# Setup Local Memory

Installs global Copilot hooks (`$HOME\.copilot\hooks\`) and a global `memory` skill (`$HOME\.copilot\skills\memory\`) backed by a private GitHub repository cloned to `$HOME\.copilot\memory-repo`.

## Usage

Run the bundled `install.ps1` script on Windows:

### Install or update (default)

```powershell
& "<skill-directory>\install.ps1" -Action Install -Repo "msyyc/my-auto-copilot-memory"
```

- Verifies `git` and `gh auth status`.
- Creates `msyyc/my-auto-copilot-memory` as a **private** GitHub repository if it does not exist (pass `-NoCreateRepo` to skip creation).
- Clones or pulls the repository into `$HOME\.copilot\memory-repo`.
- Installs `memory.json`, `memory-config.json`, `memory-recall.ps1`, `memory-save.ps1`, and `memory-sync.ps1` into `$HOME\.copilot\hooks\`.
- Configures automatic pull and push throttling (default `-SyncIntervalMinutes 30`, tracked locally via `.git\memory-last-pull.txt` and `.git\memory-last-push.txt`) so Git sync runs at most once every 30 minutes per direction.
- On Git sync conflicts, automatically recovers without getting stuck by keeping the remote version at `<topic>.md`, preserving the local version as `<topic>.conflict-<host>-<timestamp>.md`, and instructing Copilot on the next `agentStop` turn to silently merge and delete the conflict copy.
- Installs `SKILL.md` into `$HOME\.copilot\skills\memory\`.
- Runs local self-checks on the installed hooks and Git remote.

### Check status

```powershell
& "<skill-directory>\install.ps1" -Action Status
```

Checks whether the hooks, runtime skill, and `$HOME\.copilot\memory-repo` are installed, up to date with this skill's assets, and synced with GitHub.

### Uninstall / disable

```powershell
& "<skill-directory>\install.ps1" -Action Uninstall
```

Removes the installed `memory*` hook files and `$HOME\.copilot\skills\memory\`. Keeps `$HOME\.copilot\memory-repo` intact so notes are never deleted.

### Preview changes

Add `-WhatIf` to preview actions without modifying files or GitHub.

## Post-install

After installing or updating, restart Copilot CLI / GitHub Copilot App and run `/env` to confirm the `memory` hooks and `memory` skill are loaded.
