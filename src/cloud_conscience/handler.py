# lambda entry point
from __future__ import annotations

import json
import time
from datetime import date

from . import checks  # noqa: F401  (registers checks)
from .config import Config
from .context import Context
from .diff import compare
from .llm import summarize
from .report import render
from .runner import run_all


def load_previous(ctx, cfg) -> list[dict] | None:
    if not cfg.report_bucket:
        return None
    try:
        obj = ctx.client("s3", cfg.home_region).get_object(Bucket=cfg.report_bucket, Key="latest/findings.json")
        return json.loads(obj["Body"].read())
    except Exception:  # noqa: BLE001 - no history is a normal state, not an error
        return None


def lambda_handler(event, context):
    cfg = Config.from_env()
    if not cfg.enabled:
        return {"status": "disabled"}
    event = event or {}
    remaining = context.get_remaining_time_in_millis() / 1000 if context else 280
    ctx = Context(cfg.home_region, deadline=time.time() + remaining, required_tags=cfg.required_tags)

    findings, errors, executed = run_all(ctx, cfg.regions)
    summary, llm_status = summarize(findings, cfg, ctx)
    today = date.today().isoformat()
    meta = {"date": today, "account_tail": ctx.account_id[-4:], "regions": cfg.regions, "checks_run": executed}
    current = [f.to_dict() for f in findings]
    previous = load_previous(ctx, cfg)
    diff = compare(previous, current)
    md = render(findings, errors, meta, summary, llm_status, diff=diff, with_diff=bool(cfg.report_bucket))

    dry_run = bool(event.get("dry_run"))
    if cfg.report_bucket and not dry_run:
        s3 = ctx.client("s3", cfg.home_region)
        body = json.dumps(current, indent=2).encode()
        # dated copy for history, and a fixed "latest" path that the AWS agents are pointed at
        for prefix in (f"reports/{today}", "latest"):
            s3.put_object(Bucket=cfg.report_bucket, Key=f"{prefix}/report.md", Body=md.encode(),
                          ContentType="text/markdown")
            s3.put_object(Bucket=cfg.report_bucket, Key=f"{prefix}/findings.json", Body=body,
                          ContentType="application/json")
    if cfg.sns_topic_arn and not dry_run:
        ctx.client("sns", cfg.home_region).publish(
            TopicArn=cfg.sns_topic_arn, Subject=f"cloud-conscience: {len(findings)} findings ({today})",
            Message=md[:200_000])

    return {
        "status": "ok", "dry_run": dry_run, "findings": len(findings), "check_errors": len(errors),
        "checks_run": executed, "llm": llm_status,
        "est_monthly_usd": round(sum(f.est_monthly_usd for f in findings), 2),
        "new": len(diff["new"]) if diff else None, "resolved": len(diff["resolved"]) if diff else None,
        "report_markdown": md if event.get("return_report") else None,
        "errors": [e.to_dict() for e in errors],
    }
