# a check is just a function with @check on it
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Check:
    id: str
    lens: str
    pillar: str
    scope: str  # "regional" runs once per region, "global" runs once
    fn: Callable


REGISTRY: list[Check] = []


def check(check_id: str, lens: str, pillar: str, scope: str = "regional"):
    def deco(fn):
        REGISTRY.append(Check(check_id, lens, pillar, scope, fn))
        return fn

    return deco
