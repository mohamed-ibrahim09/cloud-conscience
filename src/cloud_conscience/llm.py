# optional. the model only ranks and explains what the checks found, it never finds anything.
# if it fails, the report falls back to a template.
from __future__ import annotations

import json

SYSTEM = (
    "You are a pragmatic cloud cost and architecture reviewer writing for the account owner. "
    "Use ONLY the findings JSON you are given. Never invent resources, prices or numbers. "
    "Write: (1) a 3-sentence executive summary, (2) the top 5 actions in priority order, each with the "
    "resource id, the monthly dollar estimate if given, and the exact next step. Plain language, no hype. Keep the whole answer under 250 words."
)


def compact(findings, limit: int = 25) -> list[dict]:
    keep = ("check_id", "lens", "pillar", "severity", "title", "resource", "region", "est_monthly_usd", "fix")
    return [{k: f.to_dict()[k] for k in keep} for f in findings[:limit]]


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
