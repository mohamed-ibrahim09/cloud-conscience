# what changed since last week (matched on check + resource + region)
from __future__ import annotations


def _key(f: dict) -> tuple:
    return (f["check_id"], f["resource"], f["region"])


def compare(previous: list[dict] | None, current: list[dict]) -> dict | None:
    if previous is None:
        return None
    prev = {_key(f): f for f in previous}
    cur = {_key(f): f for f in current}
    new = [cur[k] for k in cur.keys() - prev.keys()]
    resolved = [prev[k] for k in prev.keys() - cur.keys()]
    by_score = lambda f: -f.get("score", 0)  # noqa: E731
    return {
        "new": sorted(new, key=by_score),
        "resolved": sorted(resolved, key=by_score),
        "unchanged": len(cur.keys() & prev.keys()),
    }


def saved_per_month(diff: dict | None) -> float:
    if not diff:
        return 0.0
    return round(sum(f.get("est_monthly_usd", 0.0) for f in diff["resolved"]), 2)
