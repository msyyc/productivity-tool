---
name: write-outlook-email
description: Draft, preview, and iterate on Outlook-ready emails as standalone HTML files in the GitHub Copilot app with a one-click "Copy for Outlook" button. Use when the user wants to write, reply to, or polish an email for Outlook (status updates, announcements, replies, summaries) with live HTML preview and reliable copy-paste formatting.
---

# Write an Outlook-Ready Email

Draft and refine any Outlook email as a standalone `.html` preview file opened
side-by-side in the GitHub Copilot app's `browser` canvas, complete with a
reviewable envelope (`To`, `Cc`, `Subject`) and a one-click **`Copy for Outlook`**
button that copies clean, Outlook-safe rich HTML (with inline charts rasterized
to 2x-DPI PNGs).

This skill is for drafting, previewing, and copying into Outlook. It does
**not** send emails directly; if the user explicitly wants to send a plain-text
email through Agency instead, use the `email-send-message` skill.

## Bundled Template

Resolve the absolute path to the companion template relative to this `SKILL.md`:

- `assets/email-template.html`

Start every new draft by copying `assets/email-template.html` into the session
files/artifacts directory (or the OS temp directory if no session files
directory exists). Never create scratch preview HTML files inside a git
repository working tree.

## Workflow

### 1. Gather Context and Verify Facts First

Before writing or revising a draft:

- **Existing email threads:** If the user references a prior thread or asks to
  reply/follow up, read the thread with Agency's mail MCP (`agency mcp mail`,
  e.g. `SearchMessagesQueryParameters` and `GetMessage`) to preserve exact
  `To`/`Cc` recipients, subject conventions, prior framing, and open asks.
  Exclude automatic Out-of-Office (OOF) replies when summarizing thread context.
- **Live dashboards, trackers, and URLs:** Fetch current numbers from any
  referenced URL, dashboard, or issue tracker before drafting. Verify all
  totals, deltas, percentages, and calendar days-of-week against actual dates
  (never guess a weekday name or carry stale counts forward). Explicitly note to
  the user whenever live data changed compared to an earlier draft or message.

### 2. Design Content-First, Minimalist Emails

Default to a clean, scannable layout that looks native in Outlook:

- Use plain bold section headings, concise bullet points, simple bordered
  tables, and clear descriptive links.
- **Avoid decorative HTML bloat** unless the user explicitly asks for it: skip
  gradient or colored header banners, KPI card grids, pill badges, and stacked
  CSS progress bars. They clutter the message and frequently clash in Outlook
  (especially Dark Mode).
- **Do not duplicate metrics** across multiple sections. Put each number once in
  the section where it belongs.
- **Separate distinct milestones or statuses cleanly** (for example,
  implementation vs. rollout/enablement) rather than blending two timelines into
  one ambiguous status.
- **Make risks and blockers actionable** by naming concrete owners,
  dependencies, and next steps (with target dates where known).
- **Stay concise and numbers-focused** for progress updates unless the user
  requests item-level or PR-level detail.

### 3. Preview and Iterate in the Copilot App Browser Canvas

1. Save the standalone `.html` preview file in the session files/artifacts
   directory (for example, `<session-files>/outlook-email-draft.html`).
2. Keep the top **Envelope** block (`To`, `Cc`, `Subject`) and the
   **`Copy for Outlook`** button + live status indicator **outside**
   `#email-content` so copying never includes envelope metadata or UI controls.
3. Open the file in the Copilot app's `browser` canvas using `open_canvas`
   (`canvasId: "browser"`, a stable `instanceId`, and a `file:///` URL). Check
   `list_canvas_capabilities` for `browser` if unsure of the exact input schema.
4. On every revision requested by the user:
   - Edit the `.html` file in place.
   - Reload the existing browser canvas (`invoke_canvas_action` ->
     `navigate_page` with `action: "reload"`).
   - Visually verify charts, tables, and spacing via `screenshot_page` to catch
     clipped or overlapping labels, awkward wraps, or alignment issues.
5. Keep chat updates brief during iterations: summarize what changed (and any
   live-data discrepancies found) instead of pasting the full HTML or repeating
   the entire email body in chat.

### 4. Charts and Visuals (When Needed)

When a trend, burn-down, or comparison chart genuinely helps the reader:

- Author it as a clean inline `<svg>` inside `#email-content` with explicit
  `viewBox`, `width`, and `height`, a solid white `#ffffff` background, crisp
  axes/gridlines, readable legend, and verified zero label overlap via
  `screenshot_page`.
- **Outlook strips inline `<svg>` on paste.** The bundled template automatically
  pre-renders every `<svg>` inside `#email-content` to a **2x-DPI PNG**
  (`data:image/png;base64,...`) via HTML5 `<canvas>` on page load (with an
  on-click fallback if not yet cached) and embeds it in the copied HTML as:
  `<img src="data:image/png;base64,..." width="..." alt="..." style="display:block;width:...px;max-width:100%;height:auto;border:1px solid #d9d9d9;" />`.
- When customizing SVG rasterization, always set on the cloned `<svg>` before
  serializing:
  - `xmlns="http://www.w3.org/2000/svg"`
  - explicit numeric `width` and `height` attributes
  - explicit `font-family` (`Calibri, 'Segoe UI', Arial, sans-serif`)
  - solid `#ffffff` background (both in SVG style and via `ctx.fillRect` on the
    `<canvas>` before `drawImage`) so chart labels remain legible in Outlook Dark
    Mode.

## Outlook-Safe Copy & Paste Rules

Preserve these battle-tested mechanics in every preview HTML file (already
implemented in `assets/email-template.html`):

1. **Never clone browser DOM with `getComputedStyle`.** Computed styles dump
   noisy CSS, broken flexbox rules, and hardcoded Light-Mode colors that break
   Outlook Dark Mode.
2. **Emit clean semantic Outlook HTML from a single source.** Use the template's
   `buildOutlookHtml(...)` serializer to convert `#email-content` directly into
   clean semantic tags (`<div>`, `<p>`, `<ul>`, `<ol>`, `<li>`, simple
   `<table border="1">`, `<img>`, `<a>`, `<strong>`, `<em>`). Because
   `#email-content` is the single source of truth, the preview and copied HTML
   cannot drift during iterative edits. If a draft ever requires a hand-written
   `buildOutlookHtml(...)` function instead, update `#email-content` and
   `buildOutlookHtml(...)` together on every edit.
3. **Fix Outlook line-height and paragraph/section spacing.** Outlook ignores
   `line-height` inherited from an outer `<div>` and collapses or strips `px`
   margins on `<p>`, `<ul>`, and `<li>` when pasted:
   - Put explicit inline styles directly on every `<p>` and `<li>`:
     `font-family:Calibri,'Segoe UI',Arial,sans-serif;font-size:11pt;line-height:150%;margin-top:0pt;margin-bottom:5pt;mso-margin-top-alt:0pt;mso-margin-bottom-alt:5pt;`
     (use `6pt` bottom margin for paragraphs and section headings, and
     `font-size:9.5pt;line-height:145%` for `.muted` footnotes).
   - Put `line-height:140%` directly on every `<th>` and `<td>`.
   - Insert an explicit blank spacer paragraph before every major section
     heading after the first:
     `<p style="font-family:Calibri,'Segoe UI',Arial,sans-serif;font-size:8pt;line-height:8pt;margin-top:0pt;margin-bottom:0pt;">&nbsp;</p>`
     so Outlook never collapses vertical gaps between sections.
4. **Stay Dark-Mode safe.** Never hardcode light cell backgrounds or dark text
   colors on body paragraphs, lists, or table cells in the copied Outlook HTML
   so Outlook Light and Dark themes adapt text and surface colors naturally.
5. **Use Outlook-safe tables.** Set explicit `width` (attribute + CSS, e.g.
   `width="520"` and `width:520px`, or `data-outlook-width` on the preview
   table), `cellpadding="7"`, `cellspacing="0"`, `border="1"`,
   `border-collapse:collapse;border:1px solid #bfbfbf;`, and both HTML
   `align="right"` and CSS `text-align:right` on numeric cells (`.num` class in
   the template).
6. **Use the dual clipboard copy path.** Try
   `navigator.clipboard.write([new ClipboardItem({ "text/html": ..., "text/plain": ... })])`
   first; if blocked (common on `file:///` pages or restricted webviews), fall
   back to synchronous `document.execCommand("copy")` with a `copy` event
   handler writing `text/html` and `text/plain` while selecting a temporary
   off-screen sentinel element. Always update the button label (`Copied ✓`) and
   status text (`Paste (Ctrl+V) into Outlook`) to confirm copy completion.
