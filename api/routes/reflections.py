"""Reflections endpoint — parsed from JOURNAL.md."""

import re
from fastapi import APIRouter, Query

from api.schemas import ReflectionEntry
from config import JOURNAL_FILE

router = APIRouter()


@router.get("/reflections", response_model=list[ReflectionEntry])
def list_reflections(limit: int = Query(20, ge=1, le=100)):
    """List recent reflection entries from the research journal."""
    if not JOURNAL_FILE.exists():
        return []

    content = JOURNAL_FILE.read_text()

    # Split on experiment headers: "## Exp #NNN ..."
    sections = re.split(r"(?=^## Exp #)", content, flags=re.MULTILINE)

    entries = []
    for section in sections:
        section = section.strip()
        if not section.startswith("## Exp #"):
            continue

        # Extract exp number
        num_match = re.match(r"## Exp #(\d+)", section)
        if not num_match:
            continue
        exp_num = int(num_match.group(1))

        # Extract title (first line after header)
        lines = section.split("\n")
        title = lines[0].replace(f"## Exp #{exp_num}", "").strip(" —:-")

        # Extract verdict
        verdict = "unknown"
        for line in lines:
            if "PASS" in line.upper() and "COMMITTED" in line.upper():
                verdict = "COMMITTED"
                break
            elif "PASS" in line.upper():
                verdict = "PASSED"
                break
            elif "FAIL" in line.upper() or "REVERT" in line.upper():
                verdict = "REVERTED"
                break

        entries.append(ReflectionEntry(
            exp_num=exp_num,
            title=title[:200],
            verdict=verdict,
            body=section,
        ))

    # Most recent first, limited
    entries.reverse()
    return entries[:limit]
