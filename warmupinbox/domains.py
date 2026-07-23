"""Lookalike domain suggestion and availability checking.

Cold outreach should never run on a primary brand domain. This module
generates plausible lookalike domains for a brand and checks which of
them appear unregistered (NXDOMAIN on NS lookup).
"""

from __future__ import annotations

from dataclasses import dataclass

PREFIXES = ["get", "try", "use", "join", "meet", "hello", "with", "go"]
SUFFIXES = ["hq", "app", "team", "mail", "now", "co", "labs"]
TLDS = ["com", "io", "co", "net", "org"]


@dataclass
class DomainCandidate:
    domain: str
    available: bool | None = None  # None = not checked


def suggest(brand: str, tlds: list[str] | None = None, limit: int = 40) -> list[str]:
    """Generate lookalike domain candidates for a brand name."""
    brand = brand.lower().strip().replace(" ", "")
    if not brand:
        raise ValueError("brand must be a non-empty string")
    tlds = tlds or TLDS
    names: list[str] = []
    for p in PREFIXES:
        names.append(f"{p}{brand}")
    for s in SUFFIXES:
        names.append(f"{brand}{s}")
        names.append(f"{brand}-{s}")
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        for tld in tlds:
            dom = f"{name}.{tld}"
            if dom not in seen:
                seen.add(dom)
                out.append(dom)
            if len(out) >= limit:
                return out
    return out


def check_available(domain: str, timeout: float = 5.0) -> bool | None:
    """Best-effort availability check: NXDOMAIN on NS lookup usually means
    the domain is unregistered. Returns None when the check is inconclusive
    (timeout, DNS failure). A registrar search is still the source of truth.
    """
    import dns.resolver

    try:
        dns.resolver.resolve(domain, "NS", lifetime=timeout)
        return False
    except dns.resolver.NXDOMAIN:
        return True
    except dns.resolver.NoAnswer:
        return False  # domain exists but has no NS at this node
    except Exception:
        return None


def suggest_and_check(brand: str, tlds: list[str] | None = None, limit: int = 40) -> list[DomainCandidate]:
    return [DomainCandidate(d, check_available(d)) for d in suggest(brand, tlds, limit)]
