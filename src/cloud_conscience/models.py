# shapes shared by the checks, the runner and the report
from __future__ import annotations

from dataclasses import asdict, dataclass

SEVERITY_WEIGHT = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
LENSES = ("finops", "ops", "well-architected")


def severity_for_cost(usd: float) -> str:
    if usd >= 50:
        return "high"
    if usd >= 10:
        return "medium"
    return "low"


@dataclass
class Finding:
    check_id: str
    lens: str  # one of LENSES
    pillar: str  # Well-Architected pillar this maps to
    severity: str  # critical | high | medium | low | info
    title: str
    resource: str
    region: str = "global"
    est_monthly_usd: float = 0.0  # list-price estimate, not an invoice
    detail: str = ""
    fix: str = ""

    def score(self) -> float:
        return round(self.est_monthly_usd + SEVERITY_WEIGHT[self.severity] * 25, 2)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["score"] = self.score()
        return d


@dataclass
class CheckError:
    check_id: str
    region: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)
