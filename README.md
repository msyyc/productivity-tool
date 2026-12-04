# productivity-tool
A repo to collect productivity tool

## Dictation correction

The [`correct-dictation` skill](.github/skills/correct-dictation/SKILL.md) turns
speech-to-text transcripts into fluent, natural text while preserving meaning,
tone, and the original language. It corrects likely recognition errors, grammar,
and punctuation, removes accidental repetition and fillers, and returns only
copy-ready text without explanations. Ambiguous wording is preserved rather than
guessed, especially for names, numbers, and technical terms.

Invoke it with `/correct-dictation <transcript>`, or ask:
"Correct this dictation: um could you please right a short note to the team."

The desktop app, browser bookmark installer, and tests
are in [dictation](dictation). See [dictation/README.md](dictation/README.md) for
setup and usage. The app reuses the existing repository skill above; keep the
repository layout when using it on another machine. No Copilot SDK or additional
Python packages are needed.

## GitHub to Teams identity lookup

The [`github-alias-to-teams-alias` skill](.github/skills/github-alias-to-teams-alias/SKILL.md) resolves
GitHub usernames to Teams full display names and work emails
using public GitHub evidence and Agency directory lookup.

```powershell
pwsh -NoProfile -File .\.github\skills\github-alias-to-teams-alias\lookup-github-teams.ps1 -GithubAlias msyyc
```

Corroborated results are saved in the Git-ignored
`.github\skills\github-alias-to-teams-alias\identity.json` alongside the skill
and reused without network calls.
Use `-Refresh` to recheck an entry or `-CachePath` to choose another local file.
Each cached entry stores only `githubAlias`, `teamsAlias` (full display name),
and `emailAddress`. Uncertain results are returned but not cached.
Existing version 1 caches are migrated automatically.
Mappings are corroborated, not authoritative linked-account proof.

## Teams channel exporter

The [`teams-export` skill](.github/skills/teams-export/SKILL.md) exports a Teams channel's root posts
created in a date range, with all available replies, to one Markdown file.
Accepts a copied channel URL or Markdown channel link. Uses Agency directly,
without a nested AI runtime; timestamps default to the machine's local timezone.
Ask: "Export this Teams channel to Markdown from 2026-09-01 inclusive to
2026-09-24 exclusive: `<channel URL>`." The bundled script shows live terminal
progress; hosts without streaming support must disclose that limitation.

For standalone PowerShell usage and offline tests, see the
[exporter reference](.github/skills/teams-export/README.md):

```powershell
$channelUrl = Read-Host 'Paste the Teams channel URL'
pwsh -NoProfile -File .\.github\skills\teams-export\scripts\Export-TeamsChannel.ps1 `
    -ChannelUrl $channelUrl -StartTime '2026-09-01' -EndTime '2026-09-24' `
    -OutputDir '.\teams-export'
```

## Outlook email drafting

The [`write-outlook-email` skill](.github/skills/write-outlook-email/SKILL.md) drafts
and refines Outlook-ready emails as standalone `.html` preview files opened in the
GitHub Copilot app's browser canvas. Each preview includes a reviewable envelope
(`To`, `Cc`, `Subject`) and a **`Copy for Outlook`** button that copies clean,
Dark-Mode-safe semantic HTML with Outlook-compatible spacing, bordered tables, and
2x-DPI PNG rasterization for inline SVG charts, backed by a reusable template at
[`.github/skills/write-outlook-email/assets/email-template.html`](.github/skills/write-outlook-email/assets/email-template.html).

## timer.ps1
A simple PowerShell timer script for tracking time during tasks.

### Usage
```powershell
# Interactive mode (prompts for minutes and link)
.\timer.ps1

# With command-line parameters 
.\timer.ps1 25 https://github.com/Azure/typespec-azure/pull/3839
```

## clone_github_folder.py
A Python script to clone a specific folder from a GitHub repository using git sparse-checkout. Only the target folder is downloaded, not its parent folders.

### Usage
```bash
# Basic usage
python clone_github_folder.py <github_folder_url>

# With optional output directory
python clone_github_folder.py <github_folder_url> <output_dir>

# Example
python clone_github_folder.py https://github.com/Azure/azure-rest-api-specs/tree/6de816d0d889ec2b769015125e20f0f9aa58db2b/specification/azurefleet/resource-manager/Microsoft.AzureFleet/AzureFleet
```

## http_client_python_release.py
A Python script to automate bumping dependencies and releasing a new version of the http-client-python package in the TypeSpec repository. It handles the full release workflow including dependency updates, version bumping, building, and PR creation.

### Usage
```bash
# Basic usage
python http_client_python_release.py <path_to_typespec_repo>

# Skip PR creation (for testing)
python http_client_python_release.py <path_to_typespec_repo> --skip-pr

# Skip build step (for testing)
python http_client_python_release.py <path_to_typespec_repo> --skip-build

# Example
python http_client_python_release.py C:\dev\typespec
```

### Requirements
- Node.js and npm
- GitHub CLI (`gh`) for PR creation
- Git configured with repository access

## typespec_python_release.py
A Python script to automate bumping the `@typespec/http-client-python` dependency and releasing new versions for the Azure/autorest.python repository. It handles the full release workflow including dependency updates, version bumping, building, and PR creation.

### Usage
```bash
# Basic usage
python typespec_python_release.py <path_to_autorest_python_repo>

# Specify a different base branch
python typespec_python_release.py <path_to_autorest_python_repo> --base-branch feature-branch

# Skip PR creation (for testing)
python typespec_python_release.py <path_to_autorest_python_repo> --skip-pr

# Skip build step (for testing)
python typespec_python_release.py <path_to_autorest_python_repo> --skip-build

# Example
python typespec_python_release.py C:\dev\autorest.python --base-branch my-feature-branch
```

### Requirements
- Node.js and pnpm
- GitHub CLI (`gh`) for PR creation
- Git configured with repository access

## emitter_package_update.py
A Python script to automate bumping `@azure-tools/typespec-python` version in `emitter-package.json` for the Azure SDK for Python repository. It handles the full workflow including version detection, lock file regeneration, and PR creation.

### Usage
```bash
# Basic usage
python emitter_package_update.py <path_to_azure_sdk_for_python_repo>

# Skip PR creation (for testing)
python emitter_package_update.py <path_to_azure_sdk_for_python_repo> --skip-pr

# Specify version manually (skips auto-detection)
python emitter_package_update.py <path_to_azure_sdk_for_python_repo> --version 0.46.4

# Example
python emitter_package_update.py C:\dev\azure-sdk-for-python
```

### Requirements
- Node.js and npm
- `npm-check-updates` (auto-installed if missing)
- `tsp-client` / `@azure-tools/typespec-client-generator-cli` (auto-installed if missing)
- GitHub CLI (`gh`) for PR creation
- Git configured with repository access

## alpha_create.py
A Python script to create the `alpha` folder under `packages/http-client-python` in a TypeSpec repository. The folder contains `client.tsp` and `tspconfig.yaml` with predefined content for quick setup.

### Usage
```bash
# Basic usage
python alpha_create.py <path_to_typespec_repo>

# Example
python alpha_create.py C:/dev/typespec
```

## release_issue_create.py
A Python script to automate creating release request issues for Python SDK packages. It searches the Azure REST API specs repo for the package's `readme.python.md`, extracts the service name and target URL, then creates a properly formatted issue under `Azure/sdk-release-request` with the required labels. It also cleans up bot comments and reopens the issue if it was auto-closed.

### Usage
```bash
# Basic usage
python release_issue_create.py --sdk-name <package-name> --tag <readme-tag>

# Example
python release_issue_create.py --sdk-name managementgroups --tag package-2021-04
```

### Requirements
- GitHub CLI (`gh`) authenticated with access to Azure repos

## update_sdk_version.py
A Python script to update the version of an Azure SDK for Python package based on a PR. It checks out the PR branch (including forks), updates `_version.py`, `CHANGELOG.md`, and `pyproject.toml` (including `is_stable` and `Development Status` classifier), then commits and pushes to the PR branch.

### Usage
```bash
# Basic usage
python update_sdk_version.py <pr-link> <local-sdk-repo-path> <version>

# Example: stable release
python update_sdk_version.py https://github.com/Azure/azure-sdk-for-python/pull/45605 C:\dev\azure-sdk-for-python 1.2.0

# Example: beta release
python update_sdk_version.py https://github.com/Azure/azure-sdk-for-python/pull/45605 C:\dev\azure-sdk-for-python 1.0.0b1
```

### Requirements
- GitHub CLI (`gh`) authenticated with access to the SDK repo
- Git configured with repository access

## pr-tracker.html
A single-page HTML dashboard that tracks open GitHub PRs authored by or assigned to `msyyc` across the `microsoft/typespec`, `Azure/typespec-azure`, and `Azure/autorest.python` repositories. It also includes PRs labeled `emitter:client:python` in the typespec repo. The page displays PR stats, CI status, labels, and supports a hardcoded ignore list to hide specific PR numbers. Just open the file in a browser — no build step required.
