# run every check. one failing check must not kill the whole run.
from __future__ import annotations

from .models import CheckError, Finding
from .registry import REGISTRY, Check


def run_all(ctx, regions: list[str], checks: list[Check] | None = None) -> tuple[list[Finding], list[CheckError], int]:
    findings: list[Finding] = []
    errors: list[CheckError] = []
    executed = 0
    for c in (checks if checks is not None else REGISTRY):
        targets = regions if c.scope == "regional" else ["global"]
        for region in targets:
            if ctx.out_of_time():
                errors.append(CheckError(c.id, region, "skipped: out of time budget"))
                continue
            try:
                findings.extend(c.fn(ctx, region))
                executed += 1
            except Exception as e:  # noqa: BLE001 - a failing check must not stop the others
                code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
                errors.append(CheckError(c.id, region, f"{code}: {str(e)[:160]}"))
    findings.sort(key=lambda f: f.score(), reverse=True)
    return findings, errors, executed
