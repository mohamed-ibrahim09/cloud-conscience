# optional. the model only ranks and explains what the checks found, it never finds anything.
# if it fails, the report falls back to a template.
from __future__ import annotations

import json

SYSTEM = (
    "You are a pragmatic cloud cost and architecture reviewer writing for the account owner. "
    "Use ONLY the findings JSON you are given. Never invent resources, prices or numbers. "
    "Write three short sentences and nothing else: what matters most this week, what is driving the cost, and what "
    "can wait. No headings, no lists, no markdown, no resource ids, under 70 words. Simple English. "
    "Rules: rank security risk first, then dollars. Rows with check_id FIN-014 are month-over-month INCREASES in "
    "run-rate and FIN-017 is spend that is in use, neither is waste, so say that. When a row's detail names the cause "
    "(usage types, instance names, owners) state the cause instead of telling the reader to investigate. "
    "Rows can cover several resources: treat each row as one action. This tool is read-only and never changes "
    "anything itself, so never imply that it will."
)


def compact(findings, limit: int = 25) -> list[dict]:
    keep = ("check_id", "lens", "pillar", "severity", "title", "resource", "region", "est_monthly_usd", "fix")
    rows = []
    for f in findings[:limit]:
        d = f.to_dict()
        row = {k: d[k] for k in keep}
        if f.check_id in ("FIN-014", "FIN-017") and f.detail:
            row["detail"] = f.detail[:600]  # the drill-down is the useful part, keep it
        rows.append(row)
    return rows


def extract_text(resp: dict) -> str:
    blocks = resp["output"]["message"]["content"]
    text = "".join(b["text"] for b in blocks if "text" in b).strip()
    if not text:
        raise ValueError("model returned no text block")
    return text


def summarize(findings, cfg, ctx) -> tuple[str | None, str]:
    if not cfg.enable_llm or not cfg.model_id:
        return None, "disabled"
    if not findings:
        return None, "no findings"
    try:
        client = ctx.client("bedrock-runtime", cfg.bedrock_region)
        resp = client.converse(
            modelId=cfg.model_id,
            system=[{"text": SYSTEM}],
            messages=[{"role": "user", "content": [{"text": json.dumps(compact(findings))}]}],
            inferenceConfig={"maxTokens": cfg.max_tokens},  # newer models reject temperature
        )
        text = extract_text(resp)
        u = resp.get("usage", {})
        return text, f"ok model={cfg.model_id} in={u.get('inputTokens')} out={u.get('outputTokens')}"
    except Exception as e:  # noqa: BLE001 - model access is optional by design
        return None, f"unavailable: {type(e).__name__}: {str(e)[:140]}"
