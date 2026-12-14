---
name: analyze-missing-specotor-coverage-for-python-emitter
description: Extract missing Python emitter Spector coverage scenarios from https://azure.github.io/typespec-azure/can-i-use/http/, map each scenario to its Spector spec file, cross-reference microsoft/typespec issues, PRs, and SKIP_SPECS to classify merged/in-progress/on-hold/untracked gaps, and generate a standalone HTML table report opened in the default browser. Use when the user asks to analyze missing Python Spector coverage or check why Python emitter coverage is below 100%.
---

# Analyze Missing Spector Coverage for Python Emitter

Extract all non-passing `@azure-tools/typespec-python` scenarios from the live TypeSpec Azure coverage dashboard (`https://azure.github.io/typespec-azure/can-i-use/http/`), map them to their Spector `.tsp` files, cross-reference `microsoft/typespec` issues, PRs, commits, and `SKIP_SPECS`, and generate a standalone `.html` table report.

## Prerequisites

- **Python 3** available on `PATH`.
- **GitHub CLI (`gh`)** installed and authenticated to read issues, PRs, and commits in `microsoft/typespec`, `Azure/typespec-azure`, and `Azure/autorest.python`.
- Network access to `https://azure.github.io/typespec-azure/can-i-use/http/`, `https://typespec.blob.core.windows.net/coverages/`, and GitHub.
- Do **not** rely on local `typespec` or `typespec-azure` clones; always pull from remote `main`.

## Data Sources

- **Dashboard config (Backlog tier patterns):** `https://azure.github.io/typespec-azure/can-i-use/http/`
- **Coverage blobs (Azure Storage container `coverages`, plural):**
  - `https://typespec.blob.core.windows.net/coverages/manifests/http-specs/latest.json`
  - `https://typespec.blob.core.windows.net/coverages/manifests/azure-http-specs/latest.json`
  - `https://typespec.blob.core.windows.net/coverages/@azure-tools/typespec-python/index.json`
  - `https://typespec.blob.core.windows.net/coverages/@azure-tools/typespec-python/reports/<version>/azure.json` (or legacy `<version>.json`)
- **Python emitter skip list & recent commits (remote `main`):**
  - `https://raw.githubusercontent.com/microsoft/typespec/main/packages/http-client-python/eng/scripts/ci/regenerate-common.ts`
  - `gh api "repos/microsoft/typespec/commits?sha=main&path=packages/http-client-python/eng/scripts/ci/regenerate-common.ts&per_page=10"`

## Workflow

### Step 1: Collect Live Coverage Snapshot and GitHub Context

Run the bundled script in `collect` mode to fetch live coverage data, group missing scenarios by tier/table/spec, read `SKIP_SPECS` from remote `microsoft/typespec` `main`, and pull open Python issues, open PRs, and recent remote `main` commits:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python <skill-dir>/scripts/analyze_missing_spector_coverage.py collect --out temp/spector_snapshot.json
```

Optional flags:
- `--emitter <NAME>` (default `@azure-tools/typespec-python`)
- `--mode <MODE>` (default `azure`)

### Step 2: Classify Each Missing Group Against Issues, PRs, and Remote `main` Commits

Read `temp/spector_snapshot.json` and investigate each missing group (especially every **Core Tier** group):

1. Check `github_context.open_prs` and `github_context.open_issues` for direct matches.
2. For open `[python] add test case for <PR URL>` issues, inspect the linked upstream PR (`gh pr view <num> -R <owner/repo> --json title,files`) to see which Spector folder it added.
3. Check `github_context.recent_skip_spec_commits` and `microsoft/typespec` merged PRs on remote `main` to detect fixes already merged in `main` (for example removed from `SKIP_SPECS`) but not yet released in `@azure-tools/typespec-python`.
4. For remaining unmatched Core groups, run targeted `gh issue list -R microsoft/typespec --state all --search "<keyword>"` queries (and fetch remote `main` `.tsp` content via `https://raw.githubusercontent.com/.../main/...` if needed) to verify whether a tracking issue exists.

Assign each Core group one of these statuses:
- `Merged (pending release)` — implemented in `microsoft/typespec` `main`, waiting for `@azure-tools/typespec-python` sync/release.
- `Open PR` — ready-for-review PR exists in `microsoft/typespec`.
- `Draft PR` — draft PR exists in `microsoft/typespec`.
- `On hold / feature needed` — intentionally deferred or blocked on emitter feature design/implementation (tracked by an issue or in `SKIP_SPECS`).
- `No Python issue` — no Python emitter issue or PR found yet.

For Backlog groups, assign `Backlog / deferred` and attach any known tracking issue/PR and scope notes.

### Step 3: Write Enriched Analysis JSON and Render HTML Report

Update the snapshot JSON (or write `temp/spector_analysis.json`) with per-group fields:
- `status`: one of the statuses above
- `refs`: list of `{"label": "PR microsoft/typespec#12565", "url": "https://github.com/microsoft/typespec/pull/12565"}`
- `notes`: concise explanation of current state or why it is held
- top-level `tracker`: `{"label": "microsoft/typespec#10979", "url": "https://github.com/microsoft/typespec/issues/10979"}` (or current overarching tracker)
- top-level `takeaway`: short plain-text summary of what remains once open PRs merge and pending commits release

Then render the standalone `.html` report and open it in the default browser:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python <skill-dir>/scripts/analyze_missing_spector_coverage.py render `
  --in temp/spector_analysis.json `
  --out temp/python-spector-missing-coverage.html `
  --open
```

Clean up temporary intermediate JSON files in `temp/` when finished, keeping the generated `.html` report path (or session file) so the user can reopen it.

## Output Format

The generated `.html` report includes:
- Header with emitter version, spec manifest versions, generation timestamp, and clickable links to the live dashboard and overall tracking issue.
- Summary KPI cards (Core missing, Backlog missing, Merged/pending release, Open/Draft PRs, On hold, No Python issue).
- **Core Tier** table (`Status`, `Table`, `Group (Count)`, `Missing Scenarios`, `Spector Spec`, `Issue / PR`, `Notes`) sorted by status priority.
- **Backlog Tier** table (`Group (Count)`, `Missing Scenarios`, `Spector Spec`, `Issue / PR`, `Notes`).
- **Takeaway** callout box summarizing remaining actionable Core gaps.

In the chat reply, provide a clickable `file:///` link to the generated `.html` file plus a short summary of the counts and takeaway.

## Rules

- Always use the bundled script for data collection and HTML rendering; do not hardcode stale scenario lists or coverage percentages.
- Always use remote `main` branches (`microsoft/typespec@main` and `Azure/typespec-azure@main`) for `SKIP_SPECS`, commits, and spec links—never rely on local repo clones.
- Remember that the Azure Storage container is `coverages` (plural), even though the dashboard HTML props list `coverage`.
- Always distinguish **Core Tier** from **Backlog Tier** using the live dashboard's `Backlog` patterns.
- Always format GitHub references as `owner/repo#<number>` and make all issue, PR, and spec links clickable in the HTML report.
- Never claim a case is "no issue" without checking both open/closed `microsoft/typespec` issues and open PRs.
