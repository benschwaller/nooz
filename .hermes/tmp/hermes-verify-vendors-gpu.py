#!/usr/bin/env python3
"""Ad-hoc verification of scout-vendors-gpu output.

Checks the file against the scout skill's stated requirements:
  - File > 2 KB
  - Has explicit "No findings" section OR full Finding template
  - Each Finding has: Title, Summary, Source URL, Published Date, Source Credibility,
                      Tags, Importance, Operational Impact, Why This Matters
  - Every finding has a source URL and date
"""
import re
import sys
from pathlib import Path

FILE = Path("/mnt/d/wsl/2604/home/ben/git/nooz-hermes/workspace/findings/vendors-gpu.md")

def main() -> int:
    if not FILE.exists():
        print(f"FAIL: {FILE} does not exist")
        return 1

    text = FILE.read_text()
    size = FILE.stat().st_size
    print(f"File size: {size} bytes ({size/1024:.1f} KB)")
    print(f"Line count: {len(text.splitlines())}")

    # Requirement: > 2 KB OR explicit "No findings" section
    if size < 2048:
        if not re.search(r"\bno findings this cycle\b", text, re.IGNORECASE):
            print("FAIL: file < 2 KB and no 'No findings' section")
            return 1
        print("OK: small file but explicit 'No findings this cycle' present")
        return 0
    print("OK: file > 2 KB")

    # Count Finding blocks — format used: "## Finding N — ..."
    findings = re.findall(r"^##\s+Finding\s+\d+\b", text, re.MULTILINE)
    print(f"Finding blocks detected: {len(findings)}")
    if not findings:
        print("FAIL: no '## Finding N' blocks")
        return 1

    # Required template fields per scout-vendors-gpu.md
    required_fields = [
        "**Title:**",
        "**Summary:**",
        "**Source URL:**",
        "**Published Date:**",
        "**Source Credibility:**",
        "**Tags:**",
        "**Importance:**",
        "**Operational Impact:**",
        "**Why This Matters:**",
    ]

    # Split on Finding headers (## level), validate each block
    blocks = re.split(r"^##\s+Finding\s+\d+\b", text, flags=re.MULTILINE)
    # blocks[0] is preamble, blocks[1..] are the findings
    failures = []
    for i, block in enumerate(blocks[1:], start=1):
        block_label = f"Finding {i}"
        for field in required_fields:
            if field not in block:
                failures.append(f"{block_label}: missing '{field}'")
        # Source URL must be a real http(s) URL
        url_match = re.search(r"\*\*Source URL:\*\*\s*(https?://\S+)", block)
        if not url_match:
            failures.append(f"{block_label}: Source URL is not a valid http(s) link")
        else:
            url = url_match.group(1).rstrip(").,;")
            print(f"  {block_label} URL: {url[:80]}")
        # Published date present (any reasonable format)
        date_match = re.search(r"\*\*Published Date:\*\*\s*(.+)", block)
        if not date_match:
            failures.append(f"{block_label}: missing Published Date")
        else:
            date = date_match.group(1).strip()
            # Look for a 4-digit year
            if not re.search(r"\b\d{4}\b", date):
                failures.append(f"{block_label}: Published Date has no 4-digit year: '{date}'")
            else:
                print(f"  {block_label} date: {date}")

    if failures:
        print("FAIL: template gaps detected:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print(f"OK: all {len(findings)} findings have full template + URL + date")
    print("\nAD-HOC VERIFICATION PASSED")
    return 0

if __name__ == "__main__":
    sys.exit(main())