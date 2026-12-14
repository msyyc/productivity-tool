#!/usr/bin/env python3
"""Collect missing Python emitter Spector coverage and render a standalone HTML table report."""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import html
import json
import os
import re
import subprocess
import sys
import urllib.request
import webbrowser
from collections import defaultdict
from pathlib import Path
from typing import Any

DASHBOARD_URL = "https://azure.github.io/typespec-azure/can-i-use/http/"
STORAGE_BASE = "https://typespec.blob.core.windows.net/coverages"
SKIP_SPECS_RAW_URL = (
    "https://raw.githubusercontent.com/microsoft/typespec/main/"
    "packages/http-client-python/eng/scripts/ci/regenerate-common.ts"
)
DEFAULT_EMITTER = "@azure-tools/typespec-python"
DEFAULT_MODE = "azure"

MANIFESTS = [
    {
        "key": "azure-http-specs",
        "repo": "Azure/typespec-azure",
        "specs_rel": "packages/azure-http-specs/specs",
    },
    {
        "key": "http-specs",
        "repo": "microsoft/typespec",
        "specs_rel": "packages/http-specs/specs",
    },
]

STATUS_ORDER = {
    "Merged (pending release)": 1,
    "Open PR": 2,
    "Draft PR": 3,
    "On hold / feature needed": 4,
    "No Python issue": 5,
    "Backlog / deferred": 6,
    "Unclassified": 7,
}

STATUS_BADGE_CLASS = {
    "Merged (pending release)": "badge-merged",
    "Open PR": "badge-open-pr",
    "Draft PR": "badge-draft-pr",
    "On hold / feature needed": "badge-hold",
    "No Python issue": "badge-no-issue",
    "Backlog / deferred": "badge-backlog",
    "Unclassified": "badge-unclassified",
}


def fetch_text(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "python-spector-coverage-analyzer"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_json(url: str, timeout: int = 25) -> Any:
    return json.loads(fetch_text(url, timeout=timeout))


def decode_astro_value(node: Any) -> Any:
    """Decode Astro's serialized props format: [0, obj/primitive], [1, array]."""
    if isinstance(node, list) and len(node) == 2 and node[0] in (0, 1):
        tag, val = node
        if tag == 0:
            if isinstance(val, dict):
                return {k: decode_astro_value(v) for k, v in val.items()}
            return val
        if tag == 1 and isinstance(val, list):
            return [decode_astro_value(item) for item in val]
    if isinstance(node, dict):
        return {k: decode_astro_value(v) for k, v in node.items()}
    if isinstance(node, list):
        return [decode_astro_value(item) for item in node]
    return node


def fetch_backlog_patterns() -> list[str]:
    """Parse live Backlog tier patterns from the TypeSpec Azure can-i-use/http page."""
    try:
        page_html = fetch_text(DASHBOARD_URL, timeout=25)
        match = re.search(
            r'component-export="DashboardFromAzureStorage"[^>]*props="([^"]+)"',
            page_html,
        )
        if not match:
            print("WARN: Could not locate DashboardFromAzureStorage props; Backlog list empty.", file=sys.stderr)
            return []
        raw_props = json.loads(html.unescape(match.group(1)))
        props = decode_astro_value(raw_props)
        options = props.get("options", {})
        tiers = options.get("tiers", {}).get("tiers", {})
        backlog = tiers.get("Backlog", [])
        if isinstance(backlog, list):
            return [str(p) for p in backlog]
    except Exception as exc:
        print(f"WARN: Failed to parse Backlog patterns from dashboard: {exc}", file=sys.stderr)
    return []


def parse_skip_specs_text(text: str) -> list[str]:
    match = re.search(r"export const SKIP_SPECS\s*:\s*string\[\]\s*=\s*\[(.*?)\];", text, re.S)
    if not match:
        return []
    return re.findall(r'["\']([^"\']+)["\']', match.group(1))


def fetch_skip_specs() -> tuple[list[str], str]:
    text = fetch_text(SKIP_SPECS_RAW_URL, timeout=20)
    return parse_skip_specs_text(text), "github:microsoft/typespec@main"


def find_suite_report(report: dict[str, Any], package_name: str) -> dict[str, Any] | None:
    for key, val in report.items():
        if key == "generatorMetadata" or not isinstance(val, dict):
            continue
        meta = val.get("scenariosMetadata", {})
        if meta.get("packageName") == package_name:
            return val
    return None


def classify_table(manifest_key: str, scenario_name: str) -> str:
    if manifest_key == "http-specs":
        return "Standard"
    if scenario_name.startswith("Azure_ResourceManager_"):
        return "Azure Management Plane"
    return "Azure Data Plane"


def derive_group_name(spec_path: str, scenarios: list[str]) -> str:
    """Create a readable group label from the spec path and scenario names."""
    norm = spec_path.replace("\\", "/")
    folder = norm[:-len("/main.tsp")] if norm.endswith("/main.tsp") else norm
    if folder == "routes":
        # Distinguish path vs query parameter groups if scenarios share a common prefix
        if all(s.startswith("Routes_PathParameters_") for s in scenarios):
            return "Routes_PathParameters"
        if all(s.startswith("Routes_QueryParameters_") for s in scenarios):
            return "Routes_QueryParameters"
    if scenarios:
        parts = [s.split("_") for s in scenarios]
        prefix: list[str] = []
        for tokens in zip(*parts):
            if len(set(tokens)) == 1:
                prefix.append(tokens[0])
            else:
                break
        if len(prefix) >= 2:
            # Strip noisy Azure_ClientGenerator_Core_ prefix for readability while keeping context
            joined = "_".join(prefix)
            for strip_pfx in ("Azure_ClientGenerator_Core_",):
                if joined.startswith(strip_pfx) and len(joined) > len(strip_pfx):
                    joined = joined[len(strip_pfx):]
            return joined
    return folder


def run_gh_json(args: list[str]) -> Any:
    try:
        res = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
        if res.returncode != 0:
            print(f"WARN: gh {' '.join(args[:4])} failed: {res.stderr.strip()}", file=sys.stderr)
            return []
        return json.loads(res.stdout) if res.stdout.strip() else []
    except Exception as exc:
        print(f"WARN: gh invocation failed: {exc}", file=sys.stderr)
        return []


def collect_github_context() -> dict[str, Any]:
    open_issues = run_gh_json([
        "issue", "list", "-R", "microsoft/typespec",
        "--state", "open",
        "--search", 'label:"emitter:client:python" is:open',
        "--limit", "100",
        "--json", "number,title,url,labels,updatedAt",
    ])
    open_prs = run_gh_json([
        "pr", "list", "-R", "microsoft/typespec",
        "--state", "open",
        "--search", 'python OR label:"emitter:client:python"',
        "--limit", "50",
        "--json", "number,title,url,isDraft,updatedAt",
    ])
    recent_closed_test_issues = run_gh_json([
        "issue", "list", "-R", "microsoft/typespec",
        "--state", "closed",
        "--search", '"add test case for" label:"emitter:client:python"',
        "--limit", "25",
        "--json", "number,title,url,stateReason,closedAt",
    ])
    raw_commits = run_gh_json([
        "api",
        "repos/microsoft/typespec/commits?sha=main&path=packages/http-client-python/eng/scripts/ci/regenerate-common.ts&per_page=10",
    ])
    recent_skip_spec_commits = [
        {
            "sha": (c.get("sha") or "")[:10],
            "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
            "message": (((c.get("commit") or {}).get("message") or "").splitlines() or [""])[0],
            "url": c.get("html_url"),
        }
        for c in (raw_commits if isinstance(raw_commits, list) else [])
    ]
    return {
        "open_issues": open_issues,
        "open_prs": open_prs,
        "recent_closed_test_issues": recent_closed_test_issues,
        "recent_skip_spec_commits": recent_skip_spec_commits,
    }


def collect_snapshot(
    emitter: str,
    mode: str,
    skip_github: bool = False,
) -> dict[str, Any]:
    print("Fetching Backlog tier patterns from dashboard...", file=sys.stderr)
    backlog_patterns = fetch_backlog_patterns()

    print(f"Fetching {emitter} coverage index and report...", file=sys.stderr)
    idx = fetch_json(f"{STORAGE_BASE}/{emitter}/index.json")
    emitter_version = idx["version"]
    try:
        report = fetch_json(f"{STORAGE_BASE}/{emitter}/reports/{emitter_version}/{mode}.json")
        report_mode = mode
    except Exception:
        report = fetch_json(f"{STORAGE_BASE}/{emitter}/reports/{emitter_version}.json")
        report_mode = "legacy"

    skip_specs, skip_specs_source = fetch_skip_specs()
    skip_set = set(skip_specs)

    manifests_meta: dict[str, Any] = {}
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    for mcfg in MANIFESTS:
        mkey = mcfg["key"]
        print(f"Fetching manifest {mkey}...", file=sys.stderr)
        manifest = fetch_json(f"{STORAGE_BASE}/manifests/{mkey}/latest.json")
        pkg_name = manifest.get("packageName", mkey)
        suite = find_suite_report(report, pkg_name)
        results = suite.get("results", {}) if suite else {}
        manifests_meta[mkey] = {
            "package_name": pkg_name,
            "manifest_version": manifest.get("version"),
            "report_spec_version": (suite or {}).get("scenariosMetadata", {}).get("version"),
            "total_scenarios": len(manifest.get("scenarios", [])),
        }

        for scen in manifest.get("scenarios", []):
            name = scen["name"]
            status = results.get(name, "not-reported")
            if status == "pass":
                continue
            tier = "Backlog" if any(fnmatch.fnmatch(name, p) for p in backlog_patterns) else "Core"
            table = classify_table(mkey, name)
            loc = scen.get("location", {}) or {}
            spec_path = (loc.get("path") or "unknown").replace("\\", "/")
            line = (loc.get("start") or {}).get("line")

            # Split routes/main.tsp into PathParameters vs QueryParameters buckets for clarity
            bucket_hint = ""
            if spec_path == "routes/main.tsp":
                if name.startswith("Routes_PathParameters_"):
                    bucket_hint = "path"
                elif name.startswith("Routes_QueryParameters_"):
                    bucket_hint = "query"

            gkey = (tier, table, f"{mkey}:{spec_path}", bucket_hint)
            if gkey not in grouped:
                folder = spec_path[:-len("/main.tsp")] if spec_path.endswith("/main.tsp") else spec_path
                gh_url = f"https://github.com/{mcfg['repo']}/blob/main/{mcfg['specs_rel']}/{spec_path}"
                grouped[gkey] = {
                    "tier": tier,
                    "table": table,
                    "manifest": mkey,
                    "spec_path": spec_path,
                    "spec_folder": folder,
                    "in_skip_specs": folder in skip_set,
                    "github_spec_url": gh_url,
                    "scenarios": [],
                    "status": "Backlog / deferred" if tier == "Backlog" else "Unclassified",
                    "refs": [],
                    "notes": "In SKIP_SPECS." if folder in skip_set else "",
                }
            grouped[gkey]["scenarios"].append({
                "name": name,
                "coverage_status": status,
                "line": line,
            })

    groups_list: list[dict[str, Any]] = []
    for entry in grouped.values():
        entry["scenarios"].sort(key=lambda s: s["name"])
        entry["count"] = len(entry["scenarios"])
        entry["group"] = derive_group_name(
            entry["spec_path"],
            [s["name"] for s in entry["scenarios"]],
        )
        groups_list.append(entry)

    groups_list.sort(key=lambda g: (0 if g["tier"] == "Core" else 1, g["table"], g["group"]))

    gh_ctx = {} if skip_github else collect_github_context()

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "dashboard_url": DASHBOARD_URL,
        "emitter": emitter,
        "emitter_version": emitter_version,
        "mode": report_mode,
        "manifests": manifests_meta,
        "skip_specs": skip_specs,
        "skip_specs_source": skip_specs_source,
        "tracker": {
            "label": "microsoft/typespec#10979",
            "url": "https://github.com/microsoft/typespec/issues/10979",
        },
        "takeaway": "",
        "groups": groups_list,
        "github_context": gh_ctx,
    }


def render_refs(refs: list[dict[str, str]]) -> str:
    if not refs:
        return '<span class="muted">—</span>'
    parts = []
    for ref in refs:
        label = html.escape(ref.get("label", ""))
        url = html.escape(ref.get("url", ""), quote=True)
        if url:
            parts.append(f'<a href="{url}" target="_blank" rel="noopener">{label}</a>')
        else:
            parts.append(label)
    return "<br>".join(parts)


def render_spec_link(group: dict[str, Any]) -> str:
    spec_path = html.escape(group.get("spec_path", ""))
    gh_url = html.escape(group.get("github_spec_url", ""), quote=True)
    skip_tag = ' <span class="tag-skip">SKIP_SPECS</span>' if group.get("in_skip_specs") else ""
    if gh_url:
        link = f'<a href="{gh_url}" target="_blank" rel="noopener"><code>{spec_path}</code></a>'
    else:
        link = f"<code>{spec_path}</code>"
    return link + skip_tag


def render_scenarios_cell(scenarios: list[dict[str, Any]]) -> str:
    names = [s["name"] if isinstance(s, dict) else str(s) for s in scenarios]
    if len(names) <= 3:
        items = "".join(f"<li><code>{html.escape(n)}</code></li>" for n in names)
        return f'<ul class="scen-list">{items}</ul>'
    preview = ", ".join(f"<code>{html.escape(n.split('_')[-1])}</code>" for n in names[:3])
    items = "".join(f"<li><code>{html.escape(n)}</code></li>" for n in names)
    return (
        f"<details><summary>{preview} <span class=\"muted\">(+{len(names) - 3} more)</span></summary>"
        f'<ul class="scen-list">{items}</ul></details>'
    )


def render_html(data: dict[str, Any]) -> str:
    groups = data.get("groups", [])
    core_groups = [g for g in groups if g.get("tier") == "Core"]
    backlog_groups = [g for g in groups if g.get("tier") == "Backlog"]

    core_groups.sort(key=lambda g: (STATUS_ORDER.get(g.get("status", "Unclassified"), 99), g.get("table", ""), g.get("group", "")))
    backlog_groups.sort(key=lambda g: (g.get("table", ""), g.get("group", "")))

    core_total = sum(g.get("count", len(g.get("scenarios", []))) for g in core_groups)
    backlog_total = sum(g.get("count", len(g.get("scenarios", []))) for g in backlog_groups)

    counts_by_status: dict[str, int] = defaultdict(int)
    for g in core_groups:
        counts_by_status[g.get("status", "Unclassified")] += g.get("count", len(g.get("scenarios", [])))

    merged_cnt = counts_by_status["Merged (pending release)"]
    pr_cnt = counts_by_status["Open PR"] + counts_by_status["Draft PR"]
    hold_cnt = counts_by_status["On hold / feature needed"]
    no_issue_cnt = counts_by_status["No Python issue"]

    manifests = data.get("manifests", {})
    azure_ver = manifests.get("azure-http-specs", {}).get("manifest_version", "?")
    http_ver = manifests.get("http-specs", {}).get("manifest_version", "?")

    tracker = data.get("tracker") or {}
    tracker_html = ""
    if tracker.get("label") and tracker.get("url"):
        tracker_html = (
            f' · Overall tracker: <a href="{html.escape(tracker["url"], quote=True)}" '
            f'target="_blank" rel="noopener">{html.escape(tracker["label"])}</a>'
        )

    core_rows = []
    for g in core_groups:
        st = g.get("status", "Unclassified")
        badge_cls = STATUS_BADGE_CLASS.get(st, "badge-unclassified")
        cnt = g.get("count", len(g.get("scenarios", [])))
        core_rows.append(
            "<tr>"
            f'<td><span class="badge {badge_cls}">{html.escape(st)}</span></td>'
            f'<td>{html.escape(g.get("table", ""))}</td>'
            f'<td><strong>{html.escape(g.get("group", ""))}</strong> <span class="count">({cnt})</span></td>'
            f'<td>{render_scenarios_cell(g.get("scenarios", []))}</td>'
            f'<td>{render_spec_link(g)}</td>'
            f'<td>{render_refs(g.get("refs", []))}</td>'
            f'<td>{html.escape(g.get("notes", ""))}</td>'
            "</tr>"
        )

    backlog_rows = []
    for g in backlog_groups:
        cnt = g.get("count", len(g.get("scenarios", [])))
        backlog_rows.append(
            "<tr>"
            f'<td><strong>{html.escape(g.get("group", ""))}</strong> <span class="count">({cnt})</span></td>'
            f'<td>{render_scenarios_cell(g.get("scenarios", []))}</td>'
            f'<td>{render_spec_link(g)}</td>'
            f'<td>{render_refs(g.get("refs", []))}</td>'
            f'<td>{html.escape(g.get("notes", ""))}</td>'
            "</tr>"
        )

    takeaway = data.get("takeaway", "").strip()
    takeaway_html = (
        f'<section class="takeaway"><strong>Takeaway:</strong> {html.escape(takeaway)}</section>'
        if takeaway
        else ""
    )

    skip_list_html = ", ".join(f"<code>{html.escape(s)}</code>" for s in data.get("skip_specs", [])) or "<em>None</em>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Python Emitter Missing Spector Coverage ({html.escape(str(data.get("emitter_version", "")))})</title>
<style>
  :root {{
    --bg: #ffffff;
    --bg-subtle: #f6f8fa;
    --border: #d0d7de;
    --text: #1f2328;
    --muted: #59636e;
    --link: #0969da;
    --code-bg: #eff1f3;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0d1117;
      --bg-subtle: #161b22;
      --border: #30363d;
      --text: #e6edf3;
      --muted: #8b949e;
      --link: #58a6ff;
      --code-bg: #21262d;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    margin: 0;
    padding: 24px 32px 48px;
    line-height: 1.5;
  }}
  h1 {{ margin: 0 0 8px; font-size: 1.6rem; }}
  h2 {{ margin: 28px 0 12px; font-size: 1.2rem; border-bottom: 1px solid var(--border); padding-bottom: 6px; }}
  a {{ color: var(--link); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.85em;
    background: var(--code-bg);
    padding: 1px 5px;
    border-radius: 4px;
  }}
  .meta {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 20px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }}
  .kpi {{
    background: var(--bg-subtle);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .kpi-val {{ font-size: 1.5rem; font-weight: 700; line-height: 1.2; }}
  .kpi-label {{ font-size: 0.8rem; color: var(--muted); margin-top: 4px; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
    margin-bottom: 16px;
  }}
  th, td {{
    border: 1px solid var(--border);
    padding: 8px 10px;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: var(--bg-subtle);
    font-weight: 600;
    position: sticky;
    top: 0;
  }}
  tr:nth-child(even) td {{ background: color-mix(in srgb, var(--bg-subtle) 45%, transparent); }}
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
    white-space: nowrap;
  }}
  .badge-merged {{ background: #dafbe1; color: #116329; }}
  .badge-open-pr {{ background: #ddf4ff; color: #0550ae; }}
  .badge-draft-pr {{ background: #fff8c5; color: #7d4e00; }}
  .badge-hold {{ background: #fbefff; color: #6639ba; }}
  .badge-no-issue {{ background: #ffebe9; color: #a40e26; }}
  .badge-backlog {{ background: var(--code-bg); color: var(--muted); }}
  .badge-unclassified {{ background: var(--code-bg); color: var(--text); }}
  @media (prefers-color-scheme: dark) {{
    .badge-merged {{ background: #133a22; color: #7ee787; }}
    .badge-open-pr {{ background: #0d2a4a; color: #79c0ff; }}
    .badge-draft-pr {{ background: #3d2e00; color: #f2cc60; }}
    .badge-hold {{ background: #2d1b4e; color: #d2a8ff; }}
    .badge-no-issue {{ background: #490b12; color: #ffa198; }}
  }}
  .tag-skip {{
    display: inline-block;
    margin-left: 4px;
    padding: 1px 5px;
    font-size: 0.72rem;
    font-weight: 600;
    border-radius: 4px;
    background: #fff1e5;
    color: #953800;
  }}
  @media (prefers-color-scheme: dark) {{
    .tag-skip {{ background: #3d2000; color: #ffa657; }}
  }}
  .scen-list {{ margin: 4px 0 0; padding-left: 18px; }}
  .scen-list li {{ margin: 2px 0; }}
  details summary {{ cursor: pointer; }}
  .count {{ color: var(--muted); font-weight: 400; }}
  .muted {{ color: var(--muted); }}
  .local-link {{ font-size: 0.8rem; color: var(--muted); }}
  .takeaway {{
    background: var(--bg-subtle);
    border-left: 4px solid var(--link);
    border-radius: 6px;
    padding: 12px 16px;
    margin-top: 20px;
  }}
  .skip-bar {{
    font-size: 0.85rem;
    color: var(--muted);
    margin: 8px 0 18px;
  }}
</style>
</head>
<body>
  <h1>Python Emitter Missing Spector Coverage</h1>
  <div class="meta">
    Emitter: <code>{html.escape(str(data.get("emitter", "")))}</code> <code>{html.escape(str(data.get("emitter_version", "")))}</code> ({html.escape(str(data.get("mode", "")))} mode)
    · <code>@azure-tools/azure-http-specs</code> <code>{html.escape(str(azure_ver))}</code>
    · <code>@typespec/http-specs</code> <code>{html.escape(str(http_ver))}</code>
    · <a href="{html.escape(str(data.get("dashboard_url", DASHBOARD_URL)), quote=True)}" target="_blank" rel="noopener">Live Dashboard</a>{tracker_html}
    · Generated: {html.escape(str(data.get("generated_at", "")))}
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-val">{core_total}</div><div class="kpi-label">Core Missing Scenarios</div></div>
    <div class="kpi"><div class="kpi-val">{merged_cnt}</div><div class="kpi-label">Merged (Pending Release)</div></div>
    <div class="kpi"><div class="kpi-val">{pr_cnt}</div><div class="kpi-label">Open / Draft PRs</div></div>
    <div class="kpi"><div class="kpi-val">{hold_cnt}</div><div class="kpi-label">On Hold / Feature Needed</div></div>
    <div class="kpi"><div class="kpi-val">{no_issue_cnt}</div><div class="kpi-label">No Python Issue</div></div>
    <div class="kpi"><div class="kpi-val">{backlog_total}</div><div class="kpi-label">Backlog Missing Scenarios</div></div>
  </div>

  <div class="skip-bar">
    Current <code>SKIP_SPECS</code> ({html.escape(str(data.get("skip_specs_source", "")))}): {skip_list_html}
  </div>

  <h2>Core Tier ({core_total} scenarios across {len(core_groups)} groups)</h2>
  <table>
    <thead>
      <tr>
        <th style="width:155px">Status</th>
        <th style="width:140px">Table</th>
        <th style="width:180px">Group (Count)</th>
        <th>Missing Scenarios</th>
        <th>Spector Spec</th>
        <th style="width:200px">Issue / PR</th>
        <th>Notes</th>
      </tr>
    </thead>
    <tbody>
      {"".join(core_rows) or '<tr><td colspan="7" class="muted">No missing Core scenarios.</td></tr>'}
    </tbody>
  </table>

  <h2>Backlog Tier ({backlog_total} scenarios across {len(backlog_groups)} groups — intentionally deferred)</h2>
  <table>
    <thead>
      <tr>
        <th style="width:200px">Group (Count)</th>
        <th>Missing Scenarios</th>
        <th>Spector Spec</th>
        <th style="width:200px">Issue / PR</th>
        <th>Notes</th>
      </tr>
    </thead>
    <tbody>
      {"".join(backlog_rows) or '<tr><td colspan="5" class="muted">No missing Backlog scenarios.</td></tr>'}
    </tbody>
  </table>

  {takeaway_html}
</body>
</html>
"""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Analyze missing Python Spector coverage and render HTML.")
    sub = parser.add_subparsers(dest="command")

    p_collect = sub.add_parser("collect", help="Collect live coverage snapshot and GitHub context as JSON.")
    p_collect.add_argument("--out", required=True, help="Output JSON path.")
    p_collect.add_argument("--emitter", default=DEFAULT_EMITTER)
    p_collect.add_argument("--mode", default=DEFAULT_MODE)
    p_collect.add_argument("--skip-github", action="store_true", help="Skip gh CLI issue/PR queries.")

    p_render = sub.add_parser("render", help="Render standalone HTML report from snapshot/analysis JSON.")
    p_render.add_argument("--in", dest="in_path", required=True, help="Input JSON path.")
    p_render.add_argument("--out", required=True, help="Output HTML path.")
    p_render.add_argument("--open", action="store_true", help="Open the HTML file in the default browser.")

    args = parser.parse_args()
    if args.command == "collect":
        snap = collect_snapshot(args.emitter, args.mode, skip_github=args.skip_github)
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
        core_cnt = sum(g["count"] for g in snap["groups"] if g["tier"] == "Core")
        backlog_cnt = sum(g["count"] for g in snap["groups"] if g["tier"] == "Backlog")
        print(
            f"Wrote {out_path} | emitter={snap['emitter']} {snap['emitter_version']} | "
            f"Core missing={core_cnt} | Backlog missing={backlog_cnt} | "
            f"SKIP_SPECS={snap['skip_specs']}"
        )
        return 0

    if args.command == "render":
        in_path = Path(args.in_path)
        data = json.loads(in_path.read_text(encoding="utf-8"))
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_html(data), encoding="utf-8")
        print(f"Wrote HTML report: {out_path}")
        if args.open:
            webbrowser.open(out_path.as_uri())
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
