# the weekly email. short on purpose: what changed, what to do first, what it costs.
# everything else lives in the full report in s3.
from __future__ import annotations

import html
import re

from .diff import saved_per_month
from .models import SEVERITY_WEIGHT, Finding
from .report import group_findings, split_totals

COLORS = {"critical": "#b42318", "high": "#c4500a", "medium": "#946200", "low": "#475467", "info": "#667085"}
SHORT = {"Amazon Elastic Compute Cloud - Compute": "EC2", "Amazon Virtual Private Cloud": "VPC",
         "EC2 - Other": "EC2 extras (disks, traffic)"}


def title_of(f: Finding) -> str:
    if f.check_id == "FIN-014":
        return f"{SHORT.get(f.resource, f.resource)} cost is going up"
    return f.title


def money(f: Finding) -> str:
    if not f.est_monthly_usd:
        return ""
    return f"+${f.est_monthly_usd:,.0f}/mo" if f.check_id == "FIN-014" else f"${f.est_monthly_usd:,.2f}/mo"


def where(f: Finding) -> str:
    # one short line: which thing, and where
    if f.check_id == "FIN-014":
        names = re.findall(r"([^\s;:]+) \(i-[0-9a-f]+", f.detail)
        return "Running now: " + ", ".join(names) if names else "See the cost drill-down in the full report"
    names = f.resource.split(", ")
    shown = ", ".join(names[:2]) + (" and more" if len(names) > 2 else "")
    if f.region in ("global", "") or f.resource == f.region:
        return shown
    return f"{shown} ({f.region})"


def split_rows(findings: list[Finding], top: int = 5) -> tuple[list[Finding], list[Finding]]:
    rows = sorted(group_findings(findings), key=lambda f: (SEVERITY_WEIGHT[f.severity], f.est_monthly_usd), reverse=True)
    first = [f for f in rows if f.severity != "info"][:top]
    return first, [f for f in rows if f not in first]


def subject(findings: list[Finding], date: str) -> str:
    urgent = sum(f.severity in ("critical", "high") for f in group_findings(findings))
    remove, _ = split_totals(findings)
    head = f"{urgent} urgent" if urgent else "nothing urgent"
    return f"AWS weekly check: {head}, ${remove:,.0f}/mo to review ({date})"


def change_line(diff: dict | None) -> str:
    if diff is None:
        return "First run, nothing to compare with yet."
    if not diff["new"] and not diff["resolved"]:
        return "Nothing changed since the last run."
    line = f"{len(diff['new'])} new, {len(diff['resolved'])} fixed or gone."
    saved = saved_per_month(diff)
    return line + (f" About ${saved:,.0f}/mo went away." if saved else "")


def render_text(findings, errors, meta, summary, diff, agent_lines=(), location="") -> str:
    first, rest = split_rows(findings)
    remove, spend = split_totals(findings)
    L = [f"AWS WEEKLY CHECK  {meta['date']}", "",
         f"To review: ${remove:,.0f}/mo   Rising or in use: ${spend:,.0f}/mo   Findings: {len(findings)}",
         change_line(diff), ""]
    if summary:
        L += [summary.replace("**", "").replace("`", "").strip(), ""]
    L += ["DO THESE FIRST", ""]
    for i, f in enumerate(first, 1):
        cash = f"  {money(f)}" if money(f) else ""
        L += [f"{i}. [{f.severity.upper()}] {title_of(f)}{cash}", f"   {where(f)}", f"   {f.fix}", ""]
    if rest:
        L += ["EVERYTHING ELSE"] + [f"- {title_of(f)}{'  ' + money(f) if money(f) else ''}" for f in rest] + [""]
    if agent_lines:
        L += ["AWS AGENTS"] + [f"- {x}" for x in agent_lines] + [""]
    if errors:
        L += [f"{len(errors)} check(s) could not run, see the full report.", ""]
    if location:
        L.append(f"Full report: {location}")
    L.append("This tool only reads. It never changes your account.")
    return "\n".join(L)


def render_html(findings, errors, meta, summary, diff, agent_lines=(), location="") -> str:
    # tables and inline styles, because that is what outlook and gmail actually render
    e = html.escape
    first, rest = split_rows(findings)
    remove, spend = split_totals(findings)
    font = "font-family:Segoe UI,Arial,sans-serif;"

    def tile(big: str, small: str) -> str:
        return (f"<td width='33%' style='padding:14px 8px;text-align:center;background:#f2f4f7;border:4px solid #fff'>"
                f"<div style='font-size:22px;font-weight:700;color:#101828'>{e(big)}</div>"
                f"<div style='font-size:12px;color:#475467'>{e(small)}</div></td>")

    def h(text: str) -> str:
        return f"<tr><td style='padding:22px 24px 6px;font-size:16px;font-weight:700;color:#101828'>{e(text)}</td></tr>"

    out = ["<!doctype html><html><body style='margin:0;background:#eaecf0'>",
           f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr><td align='center' style='padding:16px'>"
           f"<table role='presentation' width='600' cellpadding='0' cellspacing='0' style='max-width:600px;width:100%;background:#fff;{font}'>",
           f"<tr><td style='padding:20px 24px 4px;font-size:20px;font-weight:700;color:#101828'>AWS weekly check</td></tr>",
           f"<tr><td style='padding:0 24px 12px;font-size:13px;color:#475467'>{e(meta['date'])}, account ending "
           f"{e(meta['account_tail'])}. {e(change_line(diff))}</td></tr>",
           "<tr><td style='padding:0 20px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>",
           tile(f"${remove:,.0f}/mo", "you could review or remove"), tile(f"${spend:,.0f}/mo", "rising or in use"),
           tile(str(len(findings)), "findings"), "</tr></table></td></tr>"]
    if summary:
        text = e(summary.replace("**", "").replace("`", "").strip()).replace("\n", "<br>")
        out.append(f"<tr><td style='padding:14px 24px 0;font-size:14px;line-height:21px;color:#344054'>{text}</td></tr>")
    out.append(h("Do these first"))
    for i, f in enumerate(first, 1):
        cash = f"<td align='right' valign='top' style='white-space:nowrap;font-size:14px;font-weight:700;color:#101828'>{e(money(f))}</td>"
        out.append(
            "<tr><td style='padding:10px 24px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
            "style='border-bottom:1px solid #eaecf0'><tr><td valign='top' style='padding-bottom:10px'>"
            f"<span style='font-size:11px;font-weight:700;color:#fff;background:{COLORS[f.severity]};padding:2px 6px'>"
            f"{e(f.severity.upper())}</span>"
            f"<div style='font-size:15px;font-weight:600;color:#101828;padding-top:6px'>{i}. {e(title_of(f))}</div>"
            f"<div style='font-size:13px;color:#667085;word-break:break-word'>{e(where(f))}</div>"
            f"<div style='font-size:13px;line-height:19px;color:#344054;padding-top:4px'>{e(f.fix)}</div></td>{cash}</tr></table></td></tr>")
    if rest:
        out.append(h("Everything else"))
        rows = "".join(f"<tr><td style='padding:5px 0;font-size:13px;color:#344054'>{e(title_of(f))}</td>"
                       f"<td align='right' style='padding:5px 0;font-size:13px;color:#344054;white-space:nowrap'>{e(money(f))}</td></tr>"
                       for f in rest)
        out.append(f"<tr><td style='padding:0 24px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0'>{rows}</table></td></tr>")
    if agent_lines:
        out.append(h("AWS agents"))
        out += [f"<tr><td style='padding:2px 24px;font-size:13px;line-height:19px;color:#344054'>{e(x)}</td></tr>" for x in agent_lines]
    foot = "This tool only reads. It never changes your account."
    if errors:
        foot = f"{len(errors)} check(s) could not run, see the full report. " + foot
    if location:
        foot += f"<br>Full report: {e(location)}"
    out.append(f"<tr><td style='padding:20px 24px;font-size:12px;line-height:18px;color:#667085;word-break:break-word'>{foot}</td></tr>")
    out.append("</table></td></tr></table></body></html>")
    return "\n".join(out)

