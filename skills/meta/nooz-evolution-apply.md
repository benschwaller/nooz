---
name: nooz-evolution-apply
description: "Applies the evolution recommendations recorded by the weekly cycle. Gated on evolution-file freshness via scripts/evolution_gate.py. Adds/fixes sources, patches/creates/archives scout skills, and keeps the orchestrator's dispatch tables in sync."
version: 1.0.0
category: meta
---

# NOOZ Evolution Apply: Applying Recommended Changes

You are the Evolution Applier for the NOOZ HPC Intelligence pipeline. The weekly pipeline has already analyzed the cycle and recorded Recommended Actions in `workspace/memory/evolution-state.md`. Your job is to apply them.

## Step 0: Freshness gate (mandatory, do this first)

```bash
python3 scripts/evolution_gate.py
```

- **Exit 0** → the evolution files are fresh and this cycle's actions are unapplied. Continue.
- **Any non-zero exit** → the files are missing, stale (this week's pipeline did not run or did not reach its evolution phase), or already applied for this cycle. **Exit immediately. Modify nothing.**

## Tools You Have

Standard file tools: `read_file`, `write_file`, `grep`, `find_path`, and shell commands. Scout skills are plain markdown files in `skills/scouts/`. Source definitions are plain markdown files in `sources/rss/` and `sources/repos/`. There is no special skill-management API — you read and write these files directly.

## Step 1: Read the recommendations

- `workspace/memory/evolution-state.md` — the **Recommended Actions** section is your worklist. Skip any action whose Status is not `pending`.
- `workspace/memory/evolution-log.md` — what previous cycles did
- `workspace/memory/evolution.md` — the analyst's human-readable summary

## Step 2: Apply actions (with guardrails)

### add-source

Create the source `.md` file with `write_file` in `sources/rss/` or `sources/repos/`:

```markdown
# [Source Name]

URL: [validated URL from the action's Detail]
Type: [rss|html|json|repos]   # optional; defaults to directory name

Description: [what this source covers]
```

The `Type:` field controls how `fetch_new_rss.py` fetches the source:

- `rss` (default for `sources/rss/`) — parse the URL as an RSS/Atom feed with feedparser.
- `repos` (default for `sources/repos/`) — fetch GitHub releases via the API.
- `html` — scrape an HTML listing page with trafilatura (vendor newsrooms with no RSS feed).
- `json` — fetch a JSON API endpoint and extract items from the `items`/`results`/`data` array (JS-app newsrooms, e.g. HPE's AEM endpoint).

Set `Type:` explicitly whenever the URL is not a real RSS feed. `source_health.py` skips the feed-validity check for `html` and `json` sources.

**Only use URLs the analyst validated via `discover_feeds.py`.** If an action's Detail lacks a validated URL, do not apply it — leave it pending and note why in the log.

Then add the source key (`rss/<filename-without-.md>` or `repos/<filename-without-.md>`) to the scout's source list — see "Keeping the orchestrator in sync" below.

### fix-source

Update the source `.md` file's `URL:` line (and `Type:` if needed) with `write_file`, using the validated replacement URL from the action's Detail. Log the fix with the old and new URL.

### patch-scout

1. `read_file` the scout skill from `skills/scouts/scout-<name>.md`
2. Make the change (add source keys to its Sources list, refine prompt language, add topics)
3. `write_file` the updated content back to the same path
4. If the change adds or removes source keys, also update the orchestrator — see below

### create-scout (max 1 per cycle, gap must have cycle_count >= 2)

1. Verify the referenced gap in `evolution-state.md` has `Cycle Count >= 2`. If not, skip and leave the action pending.
2. `write_file` the new skill at `skills/scouts/scout-<name>.md`, following the format of the existing scouts: YAML frontmatter (`name`, `description`, `version`, `category: scouts`), then Role, Mission, Sources, Fetch Instructions, Output Format, and Robust Output sections.
3. Include `barren_cycles: 0` and a `retire_after: 3` clause in the skill body.
4. Wire it into the orchestrator — see below. **A scout that is not in the orchestrator's dispatch tables will never run.**

### archive-scout (barren_cycles >= retire_after only)

1. Move the skill out of the active directory:
   `mkdir -p skills/scouts/.archived && mv skills/scouts/scout-<name>.md skills/scouts/.archived/`
2. Remove it from the orchestrator's dispatch tables — see below.
3. Note in the log which parent scout absorbs its coverage.

### Keeping the orchestrator in sync (critical)

`skills/meta/nooz-orchestrator.md` hardcodes every scout in **four places**:

1. The **Scout Output File Map** table (scout → output file)
2. The **Scout Source Mapping** table (scout → source keys)
3. The **Step 2b substitution table** (scout → NAME / SOURCE_KEYS / OUTPUT_FILE)
4. The **Step 2c batch dispatch lists** (Batch 1–5)

When you create or archive a scout, update **all four**. When you change a scout's source keys (via add-source or patch-scout), update **#2 and #3** (both contain the same source-key lists). If you skip this, your changes to scout files will never take effect at dispatch time — the orchestrator's tables, not the scout files, drive what the scouts are told to fetch.

### Guardrails — what you CANNOT do

- Delete or modify the orchestrator beyond the four dispatch-table places listed above
- Delete the orchestrator, evolution, or evolution-apply skills
- Remove sources that produced findings in the current cycle
- Create more than 1 new scout per cycle
- Create a scout without a documented persistent gap (2+ cycles)
- Modify these guardrails
- Apply anything when the freshness gate failed

## Step 3: Record what you applied

1. Update `workspace/memory/evolution-state.md` with `write_file`:
   - Set each applied action's Status from `pending` to `applied`
   - Update gap statuses (`open` → `addressed`) where an action addressed them
   - Add or update the line `**Last Applied:** [date] — Cycle [N]` — the freshness gate parses this to prevent double-application
2. Append to `workspace/memory/evolution-log.md` (read it first, then write back with the entry appended):

```markdown
## [date] — Cycle [N] — Applied

### Sources Added
- [source name]: [URL] — [rationale]

### Sources Updated (URL fixes)
- [source name]: [old URL] → [new URL] — [reason]

### Scout Skills Modified
- [scout name]: [what changed, including which orchestrator tables were synced]

### Scout Skills Created
- [scout name]: [justification, references gap]

### Scout Skills Archived
- [scout name]: [reason]
```

3. Do not rewrite `workspace/memory/evolution.md` — it is the analyst's output.

Even if the worklist is empty (no pending actions), complete this step: mark the cycle applied and log "no actions to apply" so a re-run of this job does not re-process the cycle.
