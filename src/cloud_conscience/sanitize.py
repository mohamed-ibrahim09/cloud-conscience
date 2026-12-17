# strip ids, emails and ips so a real report can be shared
from __future__ import annotations

import re

_ID = re.compile(r"\b(i|vol|sg|vpc|nat|eni|subnet|eipalloc|vpce|snap|ami|ws|rtb|igw|acl)-[0-9a-f]{8,17}\b")
_ACCOUNT = re.compile(r"\b\d{12}\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_ARN_ACCT = re.compile(r"(arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:)\d{12}")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def redact(text: str, names: list[str] | None = None) -> str:
    text = _ARN_ACCT.sub(r"\g<1>111122223333", text)
    text = _ACCOUNT.sub("111122223333", text)
    text = _EMAIL.sub("user@example.com", text)
    text = _IPV4.sub("203.0.113.10", text)
    text = _ID.sub(lambda m: f"{m.group(1)}-xxxx{m.group(0)[-4:]}", text)
    for n in names or []:
        if n:
            text = text.replace(n, "<redacted-name>")
    return text
