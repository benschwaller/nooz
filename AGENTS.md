# NOOZ-Hermes: HPC/AI Intelligence Pipeline

This project is a multi-agent HPC/AI intelligence pipeline built on Hermes Agent.
It replaces the original nooz Python pipeline with Hermes-native primitives:
cron scheduling, skill loading, delegate_task subagents, and autonomous evolution.

## Project Rules

- Python scripts live in `scripts/`. They handle RSS/GitHub fetching with dedup.
- Scout skills live in `skills/scouts/`. Each scout monitors a domain.
- Meta skills (orchestrator, evolution, humanizer) live in `skills/meta/`.
- Source definitions live in `sources/rss/` and `sources/repos/` as markdown files.
- All output goes to `workspace/` (reports, findings, memory).
- The pipeline is driven by two weekly cron jobs: the pipeline job
  (Monday 08:00) runs scouts, curation, report, and evolution ANALYSIS
  (writes recommendations to `workspace/memory/`, modifies nothing else);
  the apply job (Monday 11:00) applies those recommendations to skill and
  source files — but only if the evolution files are fresh, checked by
  `scripts/evolution_gate.py` at the start of every apply run. Both jobs'
  prompts instruct the agent to `read_file` the skill markdown directly
  from `skills/`. No `~/.hermes/skills/` installation or symlink is needed —
  the repo is self-contained.

## Running the Pipeline

```bash
# Manual run (from this directory):
hermes chat -q "Read skills/meta/nooz-orchestrator.md and execute the full weekly pipeline."

# The cron job handles this automatically on schedule.
```

## Model Configuration

Model tiering is managed via `model-lists.yaml` at the project root. Edit the
weak/strong lists there, then apply to the hermes config:

```bash
python3 scripts/sync-models.py
```

The weekly cron job automatically runs `sync-models.py` as step 0 of every
pipeline execution, so cron snapshots are refreshed from `model-lists.yaml`
before any scraping or spending occurs. Manual runs should do the same.

If the cron job fails with a "config drifted" error, the snapshot is stale.
Run `sync-models.py` first, then either re-pin the job via the edit command
shown in the error or delete and recreate it:

To verify no `:free` variants or `openrouter/free` leaked in:

```bash
python3 scripts/verify_no_free_models.py
```

**Hard rule:** never use `:free` suffixes or the literal `openrouter/free` model ID.

## Dependencies

```bash
pip install feedparser requests trafilatura pyyaml
```

## Key Files

- `model-lists.yaml` — Weak/strong model lists; edit this to change models
- `scripts/fetch_new_rss.py` — RSS + GitHub release fetcher with dedup
- `scripts/source_health.py` — Source health checker
- `scripts/sync-models.py` — Apply model-lists.yaml to ~/.hermes/config.yaml
- `scripts/setup.py` — Bootstrap a fresh clone (syncs models, creates both cron jobs)
- `scripts/verify_no_free_models.py` — Check no `:free` models leaked in
- `scripts/evolution_gate.py` — Freshness gate for the evolution-apply cron job
- `skills/meta/nooz-orchestrator.md` — Pipeline orchestrator
- `skills/meta/nooz-evolution.md` — Evolution analysis (records recommended actions)
- `skills/meta/nooz-evolution-apply.md` — Applies recommended actions (gated)
- `skills/scouts/*.md` — Scout skill files (one per domain)
- `workspace/memory/seen-items.jsonl` — Dedup registry (auto-populated)
- `workspace/memory/evolution-state.md` — Persistent gap tracking
- `workspace/memory/evolution-log.md` — Change log for all autonomous modifications

## Development Notes

Lessons from building and debugging the evolution system (2026-09). Read
before changing skills, cron jobs, or the evolution flow.

### Skills are plain markdown — there is no skill_manage tool

Hermes has no `skill_manage` API. Scout and meta skills are ordinary
markdown files in `skills/`, read at runtime via `read_file` and modified
via `write_file`/shell. The original evolution skill instructed the agent to
use `skill_manage(action='patch')` — a tool that does not exist — which
silently broke skill updates for 9 cycles (analysis ran, nothing was ever
applied). Never reference `skill_manage` in skill files or prompts.

### The orchestrator hardcodes every scout in FOUR places

`skills/meta/nooz-orchestrator.md` lists each scout in: (1) the Scout Output
File Map, (2) the Scout Source Mapping, (3) the Step 2b substitution table,
and (4) the Step 2c batch lists. The dispatch prompt carries the source
keys, so these tables — not the scout files — drive what scouts actually
fetch. Any change to a scout's sources or roster must update all four
places, or it never takes effect. `nooz-evolution-apply.md` encodes this
rule for the apply agent; keep it if you refactor.

### Cron jobs are snapshots — recreate to update

`hermes cron create` pins the prompt and a model snapshot at creation
time. Editing repo skill files fixes what future runs read (jobs
`read_file` from the repo), but the job's own prompt only changes when the
job is recreated. `scripts/setup.py` detects prompt drift by comparing the
installed prompt against its own and does remove + recreate (this also
refreshes the model snapshot — the fix for "config drifted" errors). After
changing `CRON_PROMPT`/`APPLY_PROMPT` in setup.py, re-run
`python3 scripts/setup.py --yes`.

Useful CLI: `hermes cron list | run <id> | remove <id> | status | runs`.
`cron run <id>` fires on the next scheduler tick and needs the gateway
running (`hermes cron status`). Job state lives in `~/.hermes/cron/jobs.json`.

### The freshness gate contract

`scripts/evolution_gate.py` exits 0 only when `evolution-state.md` exists,
was modified within 24 h, and its `**Current Cycle:**` has not been applied
(`**Last Applied:** ... Cycle N` where N >= current blocks). The analysis
phase MUST preserve the `**Last Applied:**` line when rewriting state, and
the apply phase MUST write it — the gate's double-apply protection depends
on that handshake. Manual late runs can pass `--max-age-hours`.

### workspace/memory is production state — be careful

`seen-items.jsonl` (the dedup registry) is gitignored and unrecoverable.
Never `rm -rf workspace/memory`; clean up test fixtures file-by-file. The
three `evolution*.md` files are versioned and restorable via git. Losing
seen-items.jsonl is not data loss (the report is canonical) but causes
article re-encounters and a noisier next cycle.

### Environment gotchas

- `python3` is miniconda (`~/miniconda3/bin/python3`). It needs `pyyaml` for
  `sync-models.py`/`setup.py` — a missing yaml made step 0 of the weekly
  cron job fail silently for weeks.
- Editor diagnostics may show false import errors (the language server
  doesn't resolve miniconda); `python3 -m py_compile <file>` is the reliable
  syntax check.
- `model-lists.yaml` `strong[0]` is `deepseek/deepseek-v4-pro`; the README
  tiering table (minimax-m3) is stale — trust the yaml.

### Validating changes to the evolution flow

1. `python3 -m py_compile` any touched script.
2. Exercise the gate: `python3 scripts/evolution_gate.py` (expect BLOCKED
   when stale/missing/already-applied).
3. Live-test the apply job: `hermes cron run <apply-job-id>`, then check
   `git status` — the apply agent should only ever modify files under
   `workspace/memory/` plus its intended targets (skills/, sources/,
   orchestrator tables). Everything outside `workspace/` is versioned, so
   `git restore` is the safety net.
