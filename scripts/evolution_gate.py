#!/usr/bin/env python3
"""
evolution_gate.py — freshness gate for the nooz-evolution-apply cron job.

The apply job must run this script first and exit without modifying
anything on any non-zero exit code.

Checks (in order):
  1. workspace/memory/evolution-state.md exists
     exit 2 — the weekly pipeline has never completed its evolution phase.
  2. The state file was modified within --max-age-hours (default 24)
     exit 1 — stale: this week's pipeline did not run or did not reach its
     evolution phase, so the recorded recommendations are from an old cycle.
  3. The current cycle has not already been applied
     ("**Last Applied:** ... Cycle N" with N >= Current Cycle)
     exit 1 — already applied; re-running would double-apply.

Exit 0 means: fresh, unapplied recommendations — safe to apply.

Usage:
    python3 scripts/evolution_gate.py
    python3 scripts/evolution_gate.py --max-age-hours 48   # manual late run
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = PROJECT_ROOT / "workspace" / "memory" / "evolution-state.md"

CURRENT_CYCLE_RE = re.compile(r"\*\*Current Cycle:\*\*\s*(\d+)")
LAST_APPLIED_RE = re.compile(r"\*\*Last Applied:\*\*.*?Cycle\s*(\d+)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=24.0,
        help="max age of evolution-state.md to count as fresh (default: 24)",
    )
    args = parser.parse_args()

    if not STATE_FILE.is_file():
        print(
            "evolution-gate: BLOCKED — workspace/memory/evolution-state.md does not "
            "exist. The weekly pipeline has never completed its evolution phase."
        )
        return 2

    age_hours = (time.time() - STATE_FILE.stat().st_mtime) / 3600.0
    if age_hours > args.max_age_hours:
        print(
            f"evolution-gate: BLOCKED — evolution-state.md is {age_hours:.1f} h old "
            f"(max {args.max_age_hours} h). This week's pipeline did not run or did "
            "not reach its evolution phase; the recommendations are from an old cycle."
        )
        return 1

    text = STATE_FILE.read_text(encoding="utf-8")

    cycle_match = CURRENT_CYCLE_RE.search(text)
    if not cycle_match:
        print(
            "evolution-gate: BLOCKED — cannot parse '**Current Cycle:** N' from "
            "evolution-state.md. The analysis phase wrote a malformed state file."
        )
        return 1
    current_cycle = int(cycle_match.group(1))

    applied_match = LAST_APPLIED_RE.search(text)
    if applied_match and int(applied_match.group(1)) >= current_cycle:
        print(
            f"evolution-gate: BLOCKED — cycle {current_cycle} has already been "
            "applied (Last Applied is at or beyond the current cycle)."
        )
        return 1

    print(
        f"evolution-gate: OK — cycle {current_cycle} recommendations are fresh "
        f"({age_hours:.1f} h old) and unapplied. Safe to apply."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
