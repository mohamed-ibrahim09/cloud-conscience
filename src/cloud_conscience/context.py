# boto3 wrapper: cached clients, paging, and a clock so we stop before the lambda times out
from __future__ import annotations

import time


class Context:
    def __init__(self, home_region: str = "us-east-1", deadline: float | None = None,
                 session=None, required_tags: tuple[str, ...] = ("Owner", "Project"),
                 regions: tuple[str, ...] = ()):
        self.home_region = home_region
        self.deadline = deadline  # epoch seconds; checks stop starting after this
        self.required_tags = required_tags
        self.regions = tuple(regions)  # lets global checks (e.g. cost drill-down) look across regions
        self._session = session
        self._clients: dict = {}
        self._account: str | None = None

    @property
    def session(self):
        if self._session is None:
            import boto3  # imported lazily so unit tests need no AWS libraries

            self._session = boto3.session.Session()
        return self._session

    def client(self, service: str, region: str | None = None):
        region = self.home_region if region in (None, "global") else region
        key = (service, region)
        if key not in self._clients:
            from botocore.config import Config

            cfg = Config(retries={"max_attempts": 5, "mode": "standard"},
                         connect_timeout=5, read_timeout=20)
            self._clients[key] = self.session.client(service, region_name=region, config=cfg)
        return self._clients[key]

    @property
    def account_id(self) -> str:
        if self._account is None:
            self._account = self.client("sts").get_caller_identity()["Account"]
        return self._account

    @staticmethod
    def pages(client, operation: str, **kwargs):
        if client.can_paginate(operation):
            yield from client.get_paginator(operation).paginate(**kwargs)
        else:
            yield getattr(client, operation)(**kwargs)

    def out_of_time(self, margin: float = 20.0) -> bool:
        return self.deadline is not None and time.time() + margin > self.deadline
