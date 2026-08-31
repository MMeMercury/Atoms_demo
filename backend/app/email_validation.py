from __future__ import annotations

import re
from functools import lru_cache

import dns.exception
import dns.resolver


LOCAL_PART = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")


class InvalidEmailAddress(ValueError):
    pass


def normalize_email_address(value: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) > 254 or normalized.count("@") != 1:
        raise InvalidEmailAddress("请输入有效的邮箱地址。")
    local, domain = normalized.rsplit("@", 1)
    if not local or len(local) > 64 or not LOCAL_PART.fullmatch(local):
        raise InvalidEmailAddress("请输入有效的邮箱地址。")
    try:
        ascii_domain = domain.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise InvalidEmailAddress("请输入有效的邮箱地址。") from exc
    labels = ascii_domain.split(".")
    if (
        len(ascii_domain) > 253
        or len(labels) < 2
        or any(not label or len(label) > 63 for label in labels)
        or any(label.startswith("-") or label.endswith("-") for label in labels)
        or any(not re.fullmatch(r"[a-z0-9-]+", label) for label in labels)
    ):
        raise InvalidEmailAddress("请输入有效的邮箱地址。")
    return f"{local}@{ascii_domain}"


@lru_cache(maxsize=512)
def domain_mail_status(domain: str) -> str:
    """Return ``deliverable``, ``undeliverable`` or ``unknown``.

    MX proves that a domain accepts mail, not that an individual mailbox
    exists. Transient DNS failures intentionally remain unknown so login is
    not blocked by a resolver outage.
    """

    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=4)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return "undeliverable"
    except (dns.exception.Timeout, dns.resolver.NoNameservers):
        return "unknown"
    exchanges = [str(answer.exchange).rstrip(".") for answer in answers]
    if not exchanges or exchanges == [""]:
        return "undeliverable"
    return "deliverable"


def validate_email_domain(email: str) -> str:
    return domain_mail_status(email.rsplit("@", 1)[1])
