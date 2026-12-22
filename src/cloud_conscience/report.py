# markdown report and html page. the email is in mail.py. the tables are the real answer, the model text is a bonus.
from __future__ import annotations

import html as _html
from collections import Counter

from .diff import saved_per_month
from .models import LENSES, SEVERITY_WEIGHT, CheckError, Finding

LENS_TITLES = {"finops": "FinOps", "ops": "Ops", "well-architected": "Well-Architected"}

# month-over-month increases and in-use spend are money to review, not resources you can simply remove
SPEND_CHECKS = {"FIN-014", "FIN-017"}

# checks whose many small rows read better as one row. findings.json stays ungrouped so the diff keeps working.
GROUP_TITLES = {
    "REL-002": "S3 buckets without versioning",
    "FIN-007": "CloudWatch log groups with no retention",
    "SEC-008": "GuardDuty not enabled",
    "SUS-001": "x86 instances that could run on Graviton",
    "FIN-004": "Interface VPC endpoints",
    "FIN-015": "Running instances missing cost-allocation tags",
}


def group_findings(findings: list[Finding]) -> list[Finding]:
    buckets: dict[tuple, list[Finding]] = {}
    order: list = []
    for f in findings:
        if f.check_id in GROUP_TITLES:
            key = (f.check_id, f.lens)  # one row per check, shown at its highest severity
            if key not in buckets:
                buckets[key] = []
                order.append(key)
            buckets[key].append(f)
        else:
            order.append(f)
    out: list[Finding] = []
    for item in order:
        if isinstance(item, Finding):
            out.append(item)
            continue
        group = buckets[item]
        if len(group) == 1:
            out.append(group[0])
            continue
        group.sort(key=lambda g: SEVERITY_WEIGHT[g.severity], reverse=True)
        first = group[0]
        names = [g.resource for g in group]
        shown = ", ".join(names[:3]) + (f" +{len(names) - 3} more" if len(names) > 3 else "")
        regions = sorted({g.region for g in group})
        out.append(Finding(first.check_id, first.lens, first.pillar, first.severity,
                           f"{GROUP_TITLES[first.check_id]} ({len(group)})", shown,
                           regions[0] if len(regions) == 1 else f"{len(regions)} regions",
                           round(sum(g.est_monthly_usd for g in group), 2), first.detail, first.fix))
    out.sort(key=lambda f: f.score(), reverse=True)
    return out


def split_totals(findings: list[Finding]) -> tuple[float, float]:
    remove = sum(f.est_monthly_usd for f in findings if f.check_id not in SPEND_CHECKS)
    spend = sum(f.est_monthly_usd for f in findings if f.check_id in SPEND_CHECKS)
    return round(remove, 2), round(spend, 2)


def fallback_summary(findings: list[Finding]) -> str:
    if not findings:
        return "No findings. Either the account is tidy or the checks could not run (see the appendix)."
    remove, spend = split_totals(findings)
    lines = [f"{len(findings)} findings: about ${remove:,.0f}/month of resources you could remove or review, "
             f"plus ${spend:,.0f}/month of spend that is rising or in use. Top actions:", ""]
    for i, f in enumerate(findings[:5], 1):
        usd = f" (~${f.est_monthly_usd:,.0f}/mo)" if f.est_monthly_usd else ""
        lines.append(f"{i}. **{f.title}**{usd}: `{f.resource}` in {f.region}. {f.fix}")
    return "\n".join(lines)


def _row(f: Finding) -> str:
    usd = f"${f.est_monthly_usd:,.2f}" if f.est_monthly_usd else "-"
    title = f.title.replace("|", "/")
    return f"| {f.severity} | {title} | `{f.resource}` | {f.region} | {usd} | {f.fix.replace('|', '/')} |"


def diff_section(diff: dict | None) -> list[str]:
    if diff is None:
        return ["## Since last run", "", "First run with history, so there is nothing to compare yet.", ""]
    out = ["## Since last run", "",
           f"- **{len(diff['new'])} new**, **{len(diff['resolved'])} resolved**, {diff['unchanged']} unchanged."]
    saved = saved_per_month(diff)
    if saved:
        out.append(f"- About **${saved:,.2f}/month** of flagged resources went away.")
    for label, key in (("New", "new"), ("Resolved", "resolved")):
        rows = diff[key][:8]
        if rows:
            out += ["", f"{label}:", ""]
            out += [f"- {f['title']} (`{f['resource']}`, {f['region']})" for f in rows]
    out.append("")
    return out


def _sev_line(findings: list[Finding]) -> str:
    sev = Counter(f.severity for f in findings)
    return ", ".join(f"{sev[s]} {s}" for s in ("critical", "high", "medium", "low", "info") if sev[s])


def _coverage(meta: dict, lens: str, group_len: int) -> str:
    st = (meta.get("stats") or {}).get(lens)
    return f"{st['checks']} checks ran, {group_len} findings" if st else f"{group_len} findings"


def render(findings: list[Finding], errors: list[CheckError], meta: dict, summary: str | None,
           llm_status: str, diff: dict | None = None, with_diff: bool = False,
           grouped: list[Finding] | None = None) -> str:
    grouped = grouped if grouped is not None else group_findings(findings)
    remove, spend = split_totals(findings)
    out = [
        f"# cloud-conscience report - {meta['date']}",
        "",
        f"Account `...{meta['account_tail']}` | regions: {', '.join(meta['regions'])} | "
        f"checks run: {meta['checks_run']} | check errors: {len(errors)}",
        "",
        "## Summary",
        "",
        summary or fallback_summary(findings),
        "",
        f"*Summary source: {'LLM (' + llm_status + ')' if summary else 'template (' + llm_status + ')'}. "
        "The tables below are deterministic and are the source of truth. This agent is read-only: "
        "it never changes anything in the account.*",
        "",
        "## At a glance",
        "",
        f"- Findings: **{len(findings)}** ({_sev_line(findings)}), shown below as {len(grouped)} grouped rows",
        f"- Resources you could remove or review: **${remove:,.2f}/month** "
        "(list-price estimates, gp2->gp3 figures are savings)",
        f"- Spend under review: **${spend:,.2f}/month** "
        "(month-over-month increases and in-use public IPv4, these are not waste by themselves)",
        "",
    ]
    if with_diff:
        out += diff_section(diff)
    for lens in LENSES:
        group = [f for f in grouped if f.lens == lens]
        out += [f"## {LENS_TITLES[lens]} ({_coverage(meta, lens, len(group))})", ""]
        if not group:
            out += ["Nothing found.", ""]
            continue
        out += ["| Severity | Finding | Resource | Region | Est. $/mo | Fix |", "|---|---|---|---|---|---|"]
        out += [_row(f) for f in group[:25]]
        if len(group) > 25:
            out.append(f"\n*{len(group) - 25} more in findings.json.*")
        out.append("")
    drill = [f for f in findings if f.check_id == "FIN-014" and f.detail]
    if drill:
        out += ["## Cost drill-down", ""]
        out += [f"- **{f.resource}**: {f.detail}" for f in drill]
        out.append("")
    if errors:
        out += ["## Appendix: checks that could not run", "", "| Check | Region | Reason |", "|---|---|---|"]
        out += [f"| {e.check_id} | {e.region} | {e.message.replace('|', '/')} |" for e in errors]
        out.append("")
    return "\n".join(out)


def _plain(text: str) -> str:
    return text.replace("**", "").replace("`", "")


_CSS = ("body{font:14px/1.45 system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#1b1f24}"
        "table{border-collapse:collapse;width:100%;margin:8px 0 24px}th,td{border:1px solid #d0d7de;padding:6px 8px;"
        "text-align:left;vertical-align:top}th{background:#f6f8fa}code{background:#f6f8fa;padding:1px 4px}"
        ".critical{background:#ffebe9}.high{background:#fff1e5}.medium{background:#fff8c5}")


def render_html(findings: list[Finding], errors: list[CheckError], meta: dict, summary: str | None,
                llm_status: str, diff: dict | None, grouped: list[Finding] | None = None) -> str:
    grouped = grouped if grouped is not None else group_findings(findings)
    e = _html.escape
    remove, spend = split_totals(findings)
    parts = [f"<!doctype html><meta charset=utf-8><title>cloud-conscience {e(meta['date'])}</title><style>{_CSS}</style>",
             f"<h1>cloud-conscience report - {e(meta['date'])}</h1>",
             f"<p>Account ...{e(meta['account_tail'])} | regions: {e(', '.join(meta['regions']))} | "
             f"checks run: {meta['checks_run']} | check errors: {len(errors)} | read-only</p>",
             "<h2>Summary</h2><pre style='white-space:pre-wrap'>" + e(_plain(summary or fallback_summary(findings))) + "</pre>",
             f"<p>Findings: <b>{len(findings)}</b> ({e(_sev_line(findings))}). "
             f"Resources you could remove or review: <b>${remove:,.2f}/mo</b>. "
             f"Spend under review: <b>${spend:,.2f}/mo</b>.</p>"]
    if diff is not None:
        parts.append(f"<h2>Since last run</h2><p>{len(diff['new'])} new, {len(diff['resolved'])} resolved, "
                     f"{diff['unchanged']} unchanged.</p>")
    for lens in LENSES:
        group = [f for f in grouped if f.lens == lens]
        parts.append(f"<h2>{LENS_TITLES[lens]} ({e(_coverage(meta, lens, len(group)))})</h2>")
        if not group:
            parts.append("<p>Nothing found.</p>")
            continue
        parts.append("<table><tr><th>Severity</th><th>Finding</th><th>Resource</th><th>Region</th><th>Est. $/mo</th><th>Fix</th></tr>")
        for f in group:
            usd = f"${f.est_monthly_usd:,.2f}" if f.est_monthly_usd else "-"
            parts.append(f"<tr class='{e(f.severity)}'><td>{e(f.severity)}</td><td>{e(f.title)}</td>"
                         f"<td><code>{e(f.resource)}</code></td><td>{e(f.region)}</td><td>{usd}</td><td>{e(f.fix)}</td></tr>")
        parts.append("</table>")
    drill = [f for f in findings if f.check_id == "FIN-014" and f.detail]
    if drill:
        parts.append("<h2>Cost drill-down</h2><ul>" + "".join(
            f"<li><b>{e(f.resource)}</b>: {e(f.detail)}</li>" for f in drill) + "</ul>")
    if errors:
        parts.append("<h2>Checks that could not run</h2><ul>" + "".join(
            f"<li>{e(x.check_id)} {e(x.region)}: {e(x.message)}</li>" for x in errors) + "</ul>")
    parts.append(f"<p><small>Summary source: {e(llm_status)}. Tables are deterministic.</small></p>")
    return "\n".join(parts)
