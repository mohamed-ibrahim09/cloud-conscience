# markdown report. the tables are the real answer, the model text is a bonus.
from __future__ import annotations

from collections import Counter

from .diff import saved_per_month
from .models import LENSES, CheckError, Finding

LENS_TITLES = {"finops": "FinOps", "ops": "Ops", "well-architected": "Well-Architected"}


def fallback_summary(findings: list[Finding]) -> str:
    if not findings:
        return "No findings. Either the account is tidy or the checks could not run (see the appendix)."
    total = sum(f.est_monthly_usd for f in findings)
    lines = [f"{len(findings)} findings, with about ${total:,.0f}/month of flagged resources. Top actions:", ""]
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


def render(findings: list[Finding], errors: list[CheckError], meta: dict, summary: str | None,
           llm_status: str, diff: dict | None = None, with_diff: bool = False) -> str:
    total = sum(f.est_monthly_usd for f in findings)
    sev = Counter(f.severity for f in findings)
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
        "The tables below are deterministic and are the source of truth.*",
        "",
        "## At a glance",
        "",
        f"- Findings: **{len(findings)}** "
        f"({', '.join(f'{sev[s]} {s}' for s in ('critical', 'high', 'medium', 'low', 'info') if sev[s])})",
        f"- Estimated monthly cost of flagged resources: **${total:,.2f}** "
        "(list-price estimates, savings figures for gp2->gp3 count as savings)",
        "",
    ]
    if with_diff:
        out += diff_section(diff)
    for lens in LENSES:
        group = [f for f in findings if f.lens == lens]
        out += [f"## {LENS_TITLES[lens]} ({len(group)})", ""]
        if not group:
            out += ["Nothing found.", ""]
            continue
        out += ["| Severity | Finding | Resource | Region | Est. $/mo | Fix |", "|---|---|---|---|---|---|"]
        out += [_row(f) for f in group[:20]]
        if len(group) > 20:
            out.append(f"\n*{len(group) - 20} more in findings.json.*")
        out.append("")
    if errors:
        out += ["## Appendix: checks that could not run", "", "| Check | Region | Reason |", "|---|---|---|"]
        out += [f"| {e.check_id} | {e.region} | {e.message.replace('|', '/')} |" for e in errors]
        out.append("")
    return "\n".join(out)
