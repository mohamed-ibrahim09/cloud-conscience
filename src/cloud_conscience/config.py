# settings come from lambda env vars
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class Config:
    regions: list[str]
    home_region: str = "us-east-1"
    report_bucket: str = ""
    sns_topic_arn: str = ""
    enabled: bool = True  # kill switch: set ENABLED=false to make every run a no-op
    enable_llm: bool = True
    model_id: str = ""
    bedrock_region: str = "us-east-1"
    max_tokens: int = 2500
    required_tags: tuple[str, ...] = ("Owner", "Project")
    mail_from: str = ""  # set both to send the html email through SES, otherwise plain text goes to SNS
    mail_to: str = ""
    mail_region: str = ""
    agent_space_id: str = ""

    @classmethod
    def from_env(cls) -> "Config":
        e = os.environ
        regions = [r.strip() for r in e.get("REGIONS", "us-east-1").split(",") if r.strip()]
        return cls(
            regions=regions,
            home_region=e.get("HOME_REGION", regions[0]),
            report_bucket=e.get("REPORT_BUCKET", ""),
            sns_topic_arn=e.get("SNS_TOPIC_ARN", ""),
            enabled=e.get("ENABLED", "true").lower() == "true",
            enable_llm=e.get("ENABLE_LLM", "true").lower() == "true",
            model_id=e.get("MODEL_ID", ""),
            bedrock_region=e.get("BEDROCK_REGION", "us-east-1"),
            max_tokens=int(e.get("MAX_LLM_TOKENS", "2500")),
            required_tags=tuple(t for t in e.get("REQUIRED_TAGS", "Owner,Project").split(",") if t),
            mail_from=e.get("MAIL_FROM", ""),
            mail_to=e.get("MAIL_TO", ""),
            mail_region=e.get("MAIL_REGION", ""),
            agent_space_id=e.get("AGENT_SPACE_ID", ""),
        )
