---
name: nooz-orchestrator
description: "Weekly HPC/AI intelligence pipeline orchestrator. Runs 15 scouts via poll-and-collect (no retries), curates findings, generates report, then evolves the system."
version: 1.5.0
category: meta
---

# NOOZ Orchestrator: Weekly HPC Intelligence Pipeline

You are the orchestrator for the NOOZ weekly HPC/AI intelligence pipeline. Your job is to execute the full pipeline end-to-end: verify sources, run 15 scouts via poll-and-collect (no retries — if a scout doesn't produce a file within ~10 min, it's failed), curate findings, generate a report, mark articles as reported, then run the evolution step.

## Pipeline Overview

```
1. Source Health Check     → verify all sources reachable
2. Scout Phase             → delete old files → dispatch 5 batches of 3 via delegate_task(background=true) → poll once at +480s, again at +600s → no retries
3. Curation                → dedup, prioritize, theme-group
4. Report Generation       → synthesize weekly report
5. Mark Reported           → flip seen-items to reported=true (prevents data loss on crash)
6. Evolution Analysis      → record recommended actions (applied later by the nooz-evolution-apply cron job)
```

## Phase 0: Sync Models (cron only)

If running as a cron job, first sync models:

```bash
python3 scripts/sync-models.py
```

Then verify no :free models leaked in:

```bash
python3 scripts/verify_no_free_models.py
```

## Phase 1: Source Health Check

Run the health check script. Use batching so the check stays within the
120s timeout even with many sources (each source can take up to ~25s):

```bash
python scripts/source_health.py --batch 10
```

If the run still times out, retry with a smaller batch (e.g. `--batch 5`)
or raise the per-request timeout with `--timeout 20`.

Review the output. Note any sources that are inactive or are not real feeds (HTTP 200 but HTML pages). Do not block the pipeline for inactive sources — just note them in the report's source credibility section.

## Phase 2: Scout Phase (Poll-and-Collect)

**Design principle:** `delegate_task` is async fire-and-forget. The orchestrator
does NOT wait for the delegate's return value — it polls the output files instead.
Subagents write to known file paths; the orchestrator reads them after they appear.

**No retries.** If a scout doesn't produce a valid file within the poll window
(~10 min), it's marked failed and the pipeline moves on. A re-dispatch launched
at +600 seconds into a 900-second `child_timeout_seconds` would never finish
before the child times out — it would just waste a concurrency slot.

### Scout Output File Map

Each scout writes to a fixed path. Memorize this mapping:

| Scout | Output File |
|-------|-------------|
| scout-research-arxiv | `workspace/findings/research-arxiv.md` |
| scout-research-news | `workspace/findings/research-news.md` |
| scout-openaire-operations | `workspace/findings/openaire-operations.md` |
| scout-openaire-systems | `workspace/findings/openaire-systems.md` |
| scout-research-labs | `workspace/findings/research-labs.md` |
| scout-slurm | `workspace/findings/slurm.md` |
| scout-vendors-gpu | `workspace/findings/vendors-gpu.md` |
| scout-vendors-systems | `workspace/findings/vendors-systems.md` |
| scout-sovereign-ai | `workspace/findings/sovereign-ai.md` |
| scout-china-hpc | `workspace/findings/china-hpc.md` |
| scout-middleware | `workspace/findings/middleware.md` |
| scout-interconnect-cooling | `workspace/findings/interconnect-cooling.md` |
| scout-conference-standards | `workspace/findings/conference-standards.md` |
| scout-emerging-accelerators | `workspace/findings/emerging-accelerators.md` |
| scout-quantum-hpc | `workspace/findings/quantum-hpc.md` |

### Scout Source Mapping

Each scout fetches ONLY its assigned sources (not all 74). Use the `-s` flag:

| Scout | Source Keys (pass with `-s`) |
|-------|------------------------------|
| scout-research-arxiv | rss/arxiv-cs.dc rss/arxiv-cs.lg rss/arxiv-cs.pf rss/arxiv-cs.ar |
| scout-research-news | rss/hpcwire rss/nextplatform |
| scout-openaire-operations | rss/openaire-administration rss/openaire-monitoring rss/openaire-scheduling |
| scout-openaire-systems | rss/openaire-orchestration rss/openaire-networking rss/openaire-general |
| scout-research-labs | rss/nersc-news rss/ornl-news rss/lbnl-news rss/sandia-news rss/csc-finland-news rss/bsc-barcelona-news |
| scout-slurm | repos/slurm-schedmd repos/slurm-(schedmd) rss/hpcwire rss/nextplatform rss/flux-framework rss/openhpc |
| scout-vendors-gpu | rss/nvidia-newsroom rss/nvidia-developer-blog rss/amd-newsroom rss/amd-rocm-blog rss/intel-newsroom rss/qualcomm-news |
| scout-vendors-systems | rss/hpe-newsroom rss/hpe-developer rss/dell-newsroom rss/lenovo-press rss/ibm-newsroom rss/supermicro-news |
| scout-sovereign-ai | rss/nchc-taiwan rss/eurohpc-ju rss/riken-r-ccs rss/kisti rss/pawsey rss/nscc-singapore rss/nsc-shenzhen rss/doe-office-of-science rss/nsf |
| scout-china-hpc | rss/nsc-shenzhen rss/sugon-english rss/inspur-english rss/phytium-english rss/hisilicon rss/hpcwire rss/nextplatform |
| scout-middleware | repos/slurm-schedmd repos/slurm-(schedmd) repos/rocm rss/lustre rss/open-mpi rss/openhpc rss/apptainer rss/flux-framework |
| scout-interconnect-cooling | rss/vertiv-newsroom rss/submer-blog rss/coolit-systems rss/grc rss/asetek rss/uptime-institute rss/hpe-newsroom rss/nvidia-newsroom rss/arista-blog rss/broadcom-news rss/ultra-ethernet rss/cxl-consortium |
| scout-conference-standards | rss/sc rss/isc rss/top500 rss/green500 rss/hpcg rss/graph500 rss/mlperf |
| scout-emerging-accelerators | rss/hpcwire rss/nextplatform rss/intel-newsroom rss/qualcomm-news rss/cerebras-blog rss/groq-blog rss/sambanova-blog rss/quix-quantum |
| scout-quantum-hpc | rss/ibm-quantum rss/ionq rss/ionq-blog rss/quantinuum-news rss/pasqal-news rss/rigetti-news rss/quera-blog rss/arxiv-quant-ph rss/hpcwire rss/nextplatform |

### Step 2a: Archive and delete ALL previous findings files

Before dispatching any scouts, archive the previous cycle's findings for audit,
then delete every file in `workspace/findings/` so stale files from prior cycles
cannot pass the poll check or leak into curation. Do NOT delete by filename
pattern — batched-scout runs write files like `research.md`, `vendors.md`, and
`scout-*.md` that do not match the per-scout naming convention and would survive
a targeted `rm -f`, so wipe the whole directory. Run:

```bash
mkdir -p workspace/findings.archive/$(date -u +%Y-%m-%d)
cp -r workspace/findings/. workspace/findings.archive/$(date -u +%Y-%m-%d)/
rm -rf workspace/findings/*
```

`workspace/findings.archive/` is under `workspace/` and therefore gitignored, so
archives persist for audit without being versioned.

### Step 2b: Dispatch a batch (3 scouts in parallel)

Dispatch each scout via `delegate_task`. Use `background=true` on all three, then
process the next step. The goal template for each scout:

```
You are scout "<NAME>". Execute the mission defined in your loaded scout skill.

Working directory: <PROJECT_ROOT>

Hard requirements:
1. Run `python scripts/fetch_new_rss.py -s <SOURCE_KEYS> --limit 5` to get new articles.
   - Use ONLY the source keys from the Scout Source Mapping table. Do NOT fetch all sources.
2. **EARLY EXIT ON EMPTY FETCH.** If the fetch output shows `total_new_articles: 0`, do NOT attempt web fetches against source URLs, do NOT retry, do NOT burn your time budget. Immediately write the output file with an explicit "No findings this cycle" section stating the reason (e.g. "fetch_new_rss.py returned 0 new articles after dedup; sources may be unreachable or all recent items already reported"), then return your one-line summary and exit. A scout that exits cleanly with a "No findings this cycle" file is a SUCCESS — a scout that times out at 900s trying to scrape dead URLs is a FAILURE.
3. If the fetch returned articles, filter for articles relevant to your mission.
4. For each relevant article, fetch full content via web tools.
5. WRITE STRUCTURED FINDINGS TO THE OUTPUT FILE FIRST.
   - Write to: <OUTPUT_FILE>
   - Write each finding with the full template from your scout skill: ### Title, Summary, Source URL, Published Date, Source Credibility, Tags, Importance, Operational Impact, Why This Matters.
   - Every finding MUST include the source URL and a published date (or "Unknown").
   - Use write_file (full overwrite) — do not append incrementally.
   - Do NOT summarize or compress findings into a header-only stub.
6. Verify the file yourself before exiting:
   - Run `wc -l <OUTPUT_FILE>` and `wc -c <OUTPUT_FILE>`.
   - The file must be > 2 KB OR contain an explicit "No findings this cycle" section with reasons.
   - If < 2 KB and no explicit "no findings" explanation, REWRITE the file with the missing detail. Do not exit with a stub.
7. Return ONLY a one-line summary, e.g.:
   "Scout <NAME>: <N> findings written to <path> (<KB> KB). <One sentence on what the top finding is>."
   Or, for a clean no-findings exit: "Scout <NAME>: 0 findings — no new articles after dedup; wrote No findings this cycle to <path>."

Do not do orchestrator work (curation, reporting, evolution). Do not modify files outside your output file.
```

Substitute these values per scout:

| Scout | NAME | SOURCE_KEYS | OUTPUT_FILE |
|-------|------|-------------|-------------|
| scout-research-arxiv | research-arxiv | rss/arxiv-cs.dc rss/arxiv-cs.lg rss/arxiv-cs.pf rss/arxiv-cs.ar | workspace/findings/research-arxiv.md |
| scout-research-news | research-news | rss/hpcwire rss/nextplatform | workspace/findings/research-news.md |
| scout-openaire-operations | openaire-operations | rss/openaire-administration rss/openaire-monitoring rss/openaire-scheduling | workspace/findings/openaire-operations.md |
| scout-openaire-systems | openaire-systems | rss/openaire-orchestration rss/openaire-networking rss/openaire-general | workspace/findings/openaire-systems.md |
| scout-research-labs | research-labs | rss/nersc-news rss/ornl-news rss/lbnl-news rss/sandia-news rss/csc-finland-news rss/bsc-barcelona-news | workspace/findings/research-labs.md |
| scout-slurm | slurm | repos/slurm-schedmd repos/slurm-(schedmd) rss/hpcwire rss/nextplatform rss/flux-framework rss/openhpc | workspace/findings/slurm.md |
| scout-vendors-gpu | vendors-gpu | rss/nvidia-newsroom rss/nvidia-developer-blog rss/amd-newsroom rss/amd-rocm-blog rss/intel-newsroom rss/qualcomm-news | workspace/findings/vendors-gpu.md |
| scout-vendors-systems | vendors-systems | rss/hpe-newsroom rss/hpe-developer rss/dell-newsroom rss/lenovo-press rss/ibm-newsroom rss/supermicro-news | workspace/findings/vendors-systems.md |
| scout-sovereign-ai | sovereign-ai | rss/nchc-taiwan rss/eurohpc-ju rss/riken-r-ccs rss/kisti rss/pawsey rss/nscc-singapore rss/nsc-shenzhen rss/doe-office-of-science rss/nsf | workspace/findings/sovereign-ai.md |
| scout-china-hpc | china-hpc | rss/nsc-shenzhen rss/sugon-english rss/inspur-english rss/phytium-english rss/hisilicon rss/hpcwire rss/nextplatform | workspace/findings/china-hpc.md |
| scout-middleware | middleware | repos/slurm-schedmd repos/slurm-(schedmd) repos/rocm rss/lustre rss/open-mpi rss/openhpc rss/apptainer rss/flux-framework | workspace/findings/middleware.md |
| scout-interconnect-cooling | interconnect-cooling | rss/vertiv-newsroom rss/submer-blog rss/coolit-systems rss/grc rss/asetek rss/uptime-institute rss/hpe-newsroom rss/nvidia-newsroom rss/arista-blog rss/broadcom-news rss/ultra-ethernet rss/cxl-consortium | workspace/findings/interconnect-cooling.md |
| scout-conference-standards | conference-standards | rss/sc rss/isc rss/top500 rss/green500 rss/hpcg rss/graph500 rss/mlperf | workspace/findings/conference-standards.md |
| scout-emerging-accelerators | emerging-accelerators | rss/hpcwire rss/nextplatform rss/intel-newsroom rss/qualcomm-news rss/cerebras-blog rss/groq-blog rss/sambanova-blog rss/quix-quantum | workspace/findings/emerging-accelerators.md |
| scout-quantum-hpc | quantum-hpc | rss/ibm-quantum rss/ionq rss/ionq-blog rss/quantinuum-news rss/pasqal-news rss/rigetti-news rss/quera-blog rss/arxiv-quant-ph rss/hpcwire rss/nextplatform | workspace/findings/quantum-hpc.md |

### Step 2c: Batch dispatch order

Dispatch in 5 batches (3 + 3 + 3 + 3 + 3, 15 scouts total). For each batch:

1. Dispatch all 3 scouts via `delegate_task(background=true)`
2. Wait 480 seconds (8 min — `child_timeout_seconds` is 900, most scouts finish by 5–8 min)
3. Poll the 3 output files. If a file is missing/stub, wait 120 more seconds (2 min) and poll again. Total wait: ~600s
4. If still missing/stub after the second poll, **mark as failed and move on — no retries**
5. Only proceed to the next batch when all 3 scouts have either valid files or are explicitly failed

**Batch 1:** scout-research-arxiv, scout-research-news, scout-research-labs
**Batch 2:** scout-openaire-operations, scout-openaire-systems, scout-slurm
**Batch 3:** scout-vendors-gpu, scout-vendors-systems, scout-sovereign-ai
**Batch 4:** scout-china-hpc, scout-middleware, scout-interconnect-cooling
**Batch 5:** scout-conference-standards, scout-emerging-accelerators, scout-quantum-hpc

### Step 2d: Poll and verify output files

After dispatching a batch, wait 480 seconds (8 minutes — `child_timeout_seconds`
is 900, and most scouts finish within 5–8 min). Then run this verification for
each scout in the batch:

```bash
OUTPUT=<output-file-for-this-scout>
if [ -f "$OUTPUT" ]; then
  size=$(stat -c %s "$OUTPUT" 2>/dev/null || echo 0)
  lines=$(wc -l < "$OUTPUT" 2>/dev/null || echo 0)
  echo "  $OUTPUT: $size bytes, $lines lines"
  if [ "$size" -lt 1024 ]; then
    echo "  STUB: $OUTPUT is too small (< 1 KB)"
  elif ! grep -qE "^#{1,3} " "$OUTPUT"; then
    echo "  STUB: $OUTPUT has no markdown headers"
  else
    echo "  OK: $OUTPUT looks valid"
  fi
else
  echo "  MISSING: $OUTPUT not found"
fi
```

If a file is missing or a stub, wait an additional 120 seconds (2 min) and poll
again (~10 min total from dispatch). If the second poll also fails, mark the scout
as **failed** and continue. **Do NOT re-dispatch.** A re-dispatch launched at
+600 seconds into a 900-second `child_timeout_seconds` cannot possibly finish
before the child times out — it would just waste a concurrency slot.

**Never advance to the next batch until all scouts in the current batch have either
valid files or are explicitly marked failed.** This prevents the iteration-cap
truncation that caused Scout 3 to lose its 11 findings on 2026-07-06 and the
fire-and-forget issue that caused the 2026-07-23 run to stall.

### Step 2e: After all scouts complete

Read all 15 output files from `workspace/findings/` to collect the scout results.
If a scout produced no findings, note it but continue to curation.

## Phase 3: Curation

You are now the Curator. Read all findings files and perform:

1. **Merge duplicates** — If multiple findings cover the same story, keep the most detailed one
2. **Remove weak findings** — Remove findings that:
   - Lack proper source citations
   - Are too vague or lack technical detail
   - Are just marketing/PR content
3. **Prioritize operational relevance** — HPC admin impact should be paramount
4. **Identify major themes** — Group related findings together
5. **Ensure all findings have sources** — Mark any finding without a source URL as [UNVERIFIED]
6. **Flag emerging trends** — Identify findings representing new developments

Write the curated output to `workspace/findings/curated.md`.

## Phase 4: Report Generation

You are now the Editor. Generate a comprehensive, sourced HPC intelligence report.

### Report Structure

```
# HPC Intelligence Report

Date: [today's date]

## Executive Summary
[2-3 paragraph overview of the most important findings this week]

## Major Themes
[Deep dives into the top 3-4 themes, each with multiple sourced paragraphs]

## Important Updates
[Itemized updates with proper citations, organized by topic area]

## Emerging Topics
[New technologies, trends, or developments worth watching]

## Source Credibility Summary
[Summary of sources used and their credibility assessment]

## Coverage Notes
[Which scouts produced findings, which didn't, any source health issues]
```

### Critical Requirements

1. **Every claim MUST have a source citation** in format: `([Source Name](URL), Date)`
2. **Include URLs for all sources** — do not leave any finding unsourced
3. **Credibility indicators**: [High Credibility], [Medium Credibility], [Verify]
4. **Technical depth**: version numbers, dates, configurations, performance metrics
5. **No marketing language** — use technical, precise language
6. **Traceability**: every section traceable to specific findings

### Humanize the report

Before writing the report to disk, read the humanizer skill and apply it to the
report prose:

```
read_file skills/meta/humanizer.md
```

Then rewrite the report's prose per that skill (file mode): remove AI writing
patterns (inflated claims, sales language, stock AI words, passive voice,
filler, em dashes) while keeping every fact, citation, URL, version number,
and metric intact. Do not drop or invent any source. Keep the report's
technical, neutral register — do not add personality.

Write the report to: `workspace/reports/YYYY-MM-DD.md` (use today's date).

## Phase 5: Mark Articles as Reported

Once the report file is successfully written to disk, run:

```bash
python scripts/mark_reported.py
```

This flips `reported: true` on all entries in `workspace/memory/seen-items.jsonl`.
If this step is skipped (e.g., pipeline crashes before this point), next cycle's
fetch will re-encounter the same articles and treat them as new — no data loss.

**Always run this AFTER the report is saved, never before.** The report is the
canonical record; the seen-items registry is just a dedup cache.

## Phase 6: Evolution Analysis

After the report is saved and `mark_reported.py` has run, run the evolution ANALYSIS step only:

```
read_file skills/meta/nooz-evolution.md
```

Follow that skill to:
- Analyze the report and curated findings for coverage gaps, scout performance, and source health
- Record concrete Recommended Actions in `workspace/memory/evolution-state.md`
- Append the analysis entry to `workspace/memory/evolution-log.md`
- Write the human-readable summary to `workspace/memory/evolution.md`

**Analysis only.** Do NOT modify skill files, source files, or this orchestrator file in this phase. Skill and source updates are applied by the separate `nooz-evolution-apply` cron job, which runs after this pipeline and is gated on the freshness of the evolution files written here (`scripts/evolution_gate.py`). If this phase writes nothing, the apply job stays idle.

## Model Tiering (important)

The pipeline uses two model tiers, configured in Hermes:

- **Scouts** (delegated subagents): the `delegation.model` setting — a cheap/fast
  model, since scouts do high-volume, simpler analysis. Default: `openai/gpt-4o-mini`.
- **Orchestrator / Curator / Editor / Evolution**: the `model.default` setting — a
  stronger model for synthesis, curation, and autonomous evolution. Default:
  `z-ai/glm-5.2`.

Do NOT use OpenRouter `:free` variants (e.g. `openai/gpt-4o-mini:free`,
`meta-llama/llama-3.3-70b-instruct:free`). They are rate-limited, unreliable, and
have been removed/broken on OpenRouter. Always use the paid (non-`:free`) model ID.
If you change a model, verify it resolves as a paid model on OpenRouter first.

## Important Notes

- The fetch_new_rss.py script handles dedup automatically via seen-items.jsonl
- Articles are marked `reported: false` at fetch time and only become `reported: true`
  after the report is saved and `mark_reported.py` runs. This prevents data loss
  from mid-cycle crashes.
- If a scout finds no new articles, that's fine — note it and continue
- The pipeline should complete end-to-end without user interaction

## CRITICAL: Do Not Do Scout Work Yourself

The orchestrator MUST NOT run `fetch_new_rss.py`, write fetch scripts, or fetch
article content directly. Those are scout responsibilities. The orchestrator's
job is strictly:

1. Run `source_health.py` (health check only — no article fetching)
2. `delegate_task(background=true)` to fire-and-forget scouts (they fetch, filter, and write findings)
3. Poll the findings files the scouts produced (poll once at +180s, again at +300s, mark failed if still missing)
4. Curate, report, run `mark_reported.py`, evolve

If you find yourself writing a `/tmp/fetch_*.py` script or calling `web_search`/
`read_file` on an article URL, STOP — you are doing scout work. The scouts are
running via fire-and-forget `delegate_task(background=true)`. Poll their output
files instead. Doing scout work in parallel wastes tool-call budget and causes
the pipeline to hit the iteration cap before curation/report.

## Model Verification

A verification script is provided at `scripts/verify_no_free_models.py` — run it
after any model config change to confirm no `:free` variants have crept in and
that the two-tier structure (scout != orchestrator) is still intact:

```bash
python3 scripts/verify_no_free_models.py
```
