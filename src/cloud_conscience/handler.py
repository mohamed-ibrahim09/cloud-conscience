# lambda entry point
from __future__ import annotations

import json
import time
from datetime import date

from . import agents, mail
from . import checks  # noqa: F401  (registers checks)
from .config import Config
from .context import Context
from .diff import compare
from .llm import summarize
from .report import group_findings, render, render_html
from .runner import run_all


def load_previous(ctx, cfg) -> list[dict] | None:
    if not cfg.report_bucket:
        return None
    try:
        obj = ctx.client("s3", cfg.home_region).get_object(Bucket=cfg.report_bucket, Key="latest/findings.json")
        return json.loads(obj["Body"].read())
    except Exception:  # noqa: BLE001 - no history is a normal state, not an error
        return None


def read_text(ctx, cfg, key: str) -> str:
    try:
        return ctx.client("s3", cfg.home_region).get_object(Bucket=cfg.report_bucket, Key=key)["Body"].read().decode()
    except Exception:  # noqa: BLE001 - these files are optional
        return ""


def agent_status(ctx, cfg, save: bool) -> list[str]:
    # best effort. the weekly email must go out even if the agents are not reachable.
    if not cfg.agent_space_id:
        return []
    try:
        book = json.loads(read_text(ctx, cfg, "agents/scores.json") or '{"seen": [], "rows": []}')
    except ValueError:
        return ["agents/scores.json is not valid JSON, so agent scores are skipped."]
    try:
        task_id, verdicts = agents.latest_review(ctx, cfg.agent_space_id)
        if verdicts and task_id not in book["seen"]:
            book["seen"].append(task_id)
            today = date.today().isoformat()
            book["rows"] += [{"agent": "DevOps agent", "date": today, **v} for v in verdicts]
            if save:
                ctx.client("s3", cfg.home_region).put_object(
                    Bucket=cfg.report_bucket, Key="agents/scores.json", Body=json.dumps(book, indent=2).encode())
    except Exception as e:  # noqa: BLE001
        print(f"could not read the devops review: {type(e).__name__}: {str(e)[:200]}")
    try:
        seconds = agents.billed_seconds(ctx, cfg.agent_space_id)
    except Exception as e:  # noqa: BLE001
        print(f"could not read agent usage: {type(e).__name__}: {str(e)[:200]}")
        seconds = None
    return agents.report_lines(book["rows"], seconds)


def send(ctx, cfg, subject: str, text: str, page: str) -> str:
    if cfg.mail_from and cfg.mail_to:
        try:
            ctx.client("sesv2", cfg.mail_region or cfg.home_region).send_email(
                FromEmailAddress=cfg.mail_from, Destination={"ToAddresses": [cfg.mail_to]},
                Content={"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"}, "Body": {
                    "Html": {"Data": page, "Charset": "UTF-8"}, "Text": {"Data": text, "Charset": "UTF-8"}}}})
            return "ses"
        except Exception as e:  # noqa: BLE001 - fall through to SNS, a plain email beats no email
            print(f"ses failed, using sns: {type(e).__name__}: {str(e)[:200]}")
    if cfg.sns_topic_arn:
        ctx.client("sns", cfg.home_region).publish(TopicArn=cfg.sns_topic_arn, Subject=subject[:100], Message=text[:200_000])
        return "sns"
    return "none"


def lambda_handler(event, context):
    cfg = Config.from_env()
    if not cfg.enabled:
        return {"status": "disabled"}
    event = event or {}
    remaining = context.get_remaining_time_in_millis() / 1000 if context else 280
    ctx = Context(cfg.home_region, deadline=time.time() + remaining, required_tags=cfg.required_tags,
                  regions=tuple(cfg.regions))

    stats: dict = {}
    findings, errors, executed = run_all(ctx, cfg.regions, stats=stats)
    grouped = group_findings(findings)  # presentation only, findings.json and the diff stay per-resource
    summary, llm_status = summarize(grouped, cfg, ctx)
    today = date.today().isoformat()
    meta = {"date": today, "account_tail": ctx.account_id[-4:], "regions": cfg.regions, "checks_run": executed,
            "stats": stats}
    current = [f.to_dict() for f in findings]
    previous = load_previous(ctx, cfg)
    diff = compare(previous, current)
    md = render(findings, errors, meta, summary, llm_status, diff=diff, with_diff=bool(cfg.report_bucket),
                grouped=grouped)
    page = render_html(findings, errors, meta, summary, llm_status, diff, grouped=grouped)
    location = f"s3://{cfg.report_bucket}/latest/report.html" if cfg.report_bucket else ""
    dry_run = bool(event.get("dry_run"))
    agent_lines = agent_status(ctx, cfg, save=not dry_run)
    text = mail.render_text(findings, errors, meta, summary, diff, agent_lines, location)
    email_html = mail.render_html(findings, errors, meta, summary, diff, agent_lines, location)

    sent = "none"
    if cfg.report_bucket and not dry_run:
        s3 = ctx.client("s3", cfg.home_region)
        body = json.dumps(current, indent=2).encode()
        # dated copy for history, and a fixed "latest" path that the AWS agents are pointed at
        for prefix in (f"reports/{today}", "latest"):
            s3.put_object(Bucket=cfg.report_bucket, Key=f"{prefix}/report.md", Body=md.encode(),
                          ContentType="text/markdown")
            s3.put_object(Bucket=cfg.report_bucket, Key=f"{prefix}/findings.json", Body=body,
                          ContentType="application/json")
            s3.put_object(Bucket=cfg.report_bucket, Key=f"{prefix}/report.html", Body=page.encode(),
                          ContentType="text/html; charset=utf-8")
        # cost findings only, so the FinOps agent always has a fresh copy without the security ones
        context_md = agents.cost_context(findings, today, read_text(ctx, cfg, "agents/environment.md"))
        s3.put_object(Bucket=cfg.report_bucket, Key="agents/finops-context.md", Body=context_md.encode(),
                      ContentType="text/markdown")
    if not dry_run:
        sent = send(ctx, cfg, mail.subject(findings, today), text, email_html)

    return {
        "status": "ok", "dry_run": dry_run, "findings": len(findings), "check_errors": len(errors),
        "checks_run": executed, "llm": llm_status,
        "est_monthly_usd": round(sum(f.est_monthly_usd for f in findings), 2),
        "new": len(diff["new"]) if diff else None, "resolved": len(diff["resolved"]) if diff else None,
        "report_markdown": md if event.get("return_report") else None,
        "report_email": text if event.get("return_report") else None,
        "report_email_html": email_html if event.get("return_report") else None,
        "sent_with": sent,
        "coverage": {k: v for k, v in stats.items()},
        "errors": [e.to_dict() for e in errors],
    }
