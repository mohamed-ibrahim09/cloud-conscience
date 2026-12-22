# the bridge to the AWS agents: the cost-only file the FinOps agent reads, the score of what each agent
# got right, and how many billed seconds the DevOps agent has used.
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone

RATE_PER_SECOND = 0.0083  # DevOps agent list price for every billed task type
VERDICTS = ("confirmed", "gone", "unverified", "wrong")


def cost_context(findings, date: str, environment: str = "") -> str:
    # cost findings only. security findings must never end up in this file.
    rows = [f for f in findings if f.lens == "finops"]
    out = [f"# cloud-conscience cost findings, {date}", "",
           "Written by a weekly scanner that only reads. Dollar amounts are list-price estimates.", ""]
    if environment:
        out += ["## What this environment is", "", environment.strip(), ""]
    out += ["## Cost findings", ""]
    for f in rows:
        usd = f", about ${f.est_monthly_usd:,.2f}/month" if f.est_monthly_usd else ""
        out += [f"- {f.check_id} {f.title}: {f.resource} in {f.region}{usd}. {f.detail} Suggested: {f.fix}"]
    return "\n".join(out) + "\n"


def parse_verdicts(text: str) -> list[dict]:
    # the review skill asks the agent to end with ```verdicts [...]```. anything malformed is ignored.
    blocks = re.findall(r"```verdicts\s*(\[.*?\])\s*```", text, flags=re.S)
    if not blocks:
        return []
    try:
        rows = json.loads(blocks[-1])
    except ValueError:
        return []
    return [{"check_id": str(r.get("check_id", "")), "resource": str(r.get("resource", "")), "verdict": r["verdict"]}
            for r in rows if isinstance(r, dict) and r.get("verdict") in VERDICTS]


def spoken_text(record: dict) -> str:
    # journal messages are json inside a string. keep only what the agent said out loud: not its thinking,
    # and not the skill file it read, because that contains an example verdicts block.
    if record.get("recordType") != "message":
        return ""
    msg = record.get("content")
    try:
        while isinstance(msg, str):
            msg = json.loads(msg)
        if msg.get("role") != "assistant":
            return ""
        return "\n".join(c["text"] for c in msg["content"] if isinstance(c, dict) and isinstance(c.get("text"), str))
    except (ValueError, KeyError, TypeError, AttributeError):
        return ""


def score_line(agent: str, rows: list[dict]) -> str:
    c = Counter(r["verdict"] for r in rows if r.get("agent") == agent)
    total = sum(c.values())
    if not total:
        return f"{agent}: no reviews scored yet."
    return (f"{agent}: checked {total} findings, {c['confirmed']} confirmed, {c['gone']} already gone, "
            f"{c['unverified']} could not check, {c['wrong']} marked wrong.")


def billed_seconds(ctx, space_id: str) -> float:
    now = datetime.now(timezone.utc)
    cw = ctx.client("cloudwatch")
    total = 0.0
    for name in ("ConsumedInvestigationTime", "ConsumedEvaluationTime", "ConsumedOnDemandTime"):
        r = cw.get_metric_statistics(Namespace="AWS/AIDevOps", MetricName=name,
                                     Dimensions=[{"Name": "AgentSpaceUUID", "Value": space_id}],
                                     StartTime=now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
                                     EndTime=now, Period=86400, Statistics=["Sum"])
        total += sum(p["Sum"] for p in r["Datapoints"])
    return total


def signed_post(ctx, path: str, body: dict) -> dict:
    # the lambda runtime's boto3 does not know the devops-agent service yet, so sign the call ourselves
    import urllib.request

    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    url = f"https://dp.aidevops.{ctx.home_region}.api.aws{path}"
    req = AWSRequest(method="POST", url=url, data=json.dumps(body), headers={"Content-Type": "application/json"})
    SigV4Auth(ctx.session.get_credentials(), "aidevops", ctx.home_region).add_auth(req)
    with urllib.request.urlopen(urllib.request.Request(url, data=req.body, headers=dict(req.headers), method="POST"),
                                timeout=20) as r:
        return json.loads(r.read())


def latest_review(ctx, space_id: str) -> tuple[str, list[dict]]:
    # newest finished run of the weekly reviewer, and the verdicts it wrote
    base = f"/agent-space/{space_id}"
    tasks = signed_post(ctx, f"/backlog{base}/tasks/list", {"limit": 50, "sortField": "CREATED_AT", "order": "DESC"})["tasks"]
    for t in tasks:
        if t.get("status") != "COMPLETED" or t.get("taskType") in ("INVESTIGATION", "SYSTEM_LEARNING") or not t.get("executionId"):
            continue
        text, token = "", None
        for _ in range(20):
            body = {"executionId": t["executionId"], "limit": 100, "order": "ASC"}
            if token:
                body["nextToken"] = token
            page = signed_post(ctx, f"/journal{base}/journalRecords", body)
            text += "\n" + "\n".join(spoken_text(r) for r in page.get("records", []))
            token = page.get("nextToken")
            if not token:
                break
        return t["taskId"], parse_verdicts(text)
    return "", []


def report_lines(rows: list[dict], seconds: float | None) -> list[str]:
    lines = [score_line("FinOps agent", rows), score_line("DevOps agent", rows)]
    if seconds is not None:
        lines.append(f"DevOps agent work this month: {seconds / 60:,.0f} min, about ${seconds * RATE_PER_SECOND:,.2f} "
                     "at list price (free trial hours come off first).")
    return lines
