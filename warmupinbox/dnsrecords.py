"""Generate and verify the DNS records email deliverability depends on:
SPF, DKIM, DMARC, and MX. Generation returns paste-ready records for the
chosen provider; checking queries live DNS and reports pass/fail with fixes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PROVIDERS = {
    "google": {
        "label": "Google Workspace",
        "spf_include": "_spf.google.com",
        "mx": ["1 smtp.google.com."],
        "dkim_selectors": ["google"],
        "dkim_note": "Admin console -> Apps -> Google Workspace -> Gmail -> Authenticate email. Generate a 2048-bit key, publish the TXT it gives you, then click 'Start authentication'.",
    },
    "microsoft": {
        "label": "Microsoft 365",
        "spf_include": "spf.protection.outlook.com",
        "mx": ["0 <tenant>.mail.protection.outlook.com."],
        "dkim_selectors": ["selector1", "selector2"],
        "dkim_note": "Defender portal -> Email authentication settings -> DKIM. Enable signing; publish the two CNAMEs (selector1/selector2) it gives you.",
    },
    "ses": {
        "label": "Amazon SES",
        "spf_include": "amazonses.com",
        "mx": [],
        "dkim_selectors": [],
        "dkim_note": "SES console -> Verified identities -> your domain -> DKIM (Easy DKIM). Publish the three CNAME records it generates.",
    },
    "zoho": {
        "label": "Zoho Mail",
        "spf_include": "zohomail.com",
        "mx": ["10 mx.zoho.com.", "20 mx2.zoho.com.", "50 mx3.zoho.com."],
        "dkim_selectors": ["zmail"],
        "dkim_note": "Zoho Mail admin -> Email authentication -> DKIM. Add a selector, publish the TXT record, then verify.",
    },
}

# Selectors probed by `dns check` when the provider is unknown.
COMMON_DKIM_SELECTORS = ["google", "selector1", "selector2", "k1", "s1", "s2", "zmail", "default", "mail"]


@dataclass
class Record:
    host: str
    rtype: str
    value: str
    note: str = ""


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    fix: str = ""


def generate(domain: str, provider: str, dmarc_rua: str | None = None) -> list[Record]:
    """Return paste-ready DNS records for a fresh sending domain."""
    p = PROVIDERS.get(provider)
    if p is None:
        raise ValueError(f"unknown provider {provider!r}; choose from {', '.join(PROVIDERS)}")
    rua = dmarc_rua or f"dmarc@{domain}"
    records = [
        Record(
            host=domain,
            rtype="TXT",
            value=f'"v=spf1 include:{p["spf_include"]} ~all"',
            note="SPF: authorizes the provider to send for this domain.",
        ),
        Record(
            host=f"_dmarc.{domain}",
            rtype="TXT",
            value=f'"v=DMARC1; p=none; rua=mailto:{rua}; adkim=s; aspf=s"',
            note="DMARC: monitoring mode. Tighten to p=quarantine after 2-4 clean weeks, then p=reject.",
        ),
    ]
    for mx in p["mx"]:
        records.append(Record(host=domain, rtype="MX", value=mx, note="MX: required to receive replies and warmup mail."))
    records.append(Record(host="(provider console)", rtype="DKIM", value="see note", note=p["dkim_note"]))
    return records


def _txt(domain: str, timeout: float = 5.0) -> list[str]:
    import dns.resolver

    try:
        answers = dns.resolver.resolve(domain, "TXT", lifetime=timeout)
        return ["".join(s.decode() for s in r.strings) for r in answers]
    except Exception:
        return []


def _has_any(domain: str, rtype: str, timeout: float = 5.0) -> bool:
    import dns.resolver

    try:
        dns.resolver.resolve(domain, rtype, lifetime=timeout)
        return True
    except Exception:
        return False


def check(domain: str, dkim_selectors: list[str] | None = None) -> list[CheckResult]:
    """Query live DNS for the records that decide inbox placement."""
    results: list[CheckResult] = []

    spf = [t for t in _txt(domain) if t.lower().startswith("v=spf1")]
    if not spf:
        results.append(CheckResult("SPF", False, "no v=spf1 TXT record found",
                                   f"Add a TXT record on {domain}, e.g. \"v=spf1 include:_spf.google.com ~all\""))
    elif len(spf) > 1:
        results.append(CheckResult("SPF", False, f"{len(spf)} SPF records found (must be exactly one)",
                                   "Merge all mechanisms into a single v=spf1 record."))
    else:
        results.append(CheckResult("SPF", True, spf[0]))

    dmarc = [t for t in _txt(f"_dmarc.{domain}") if t.lower().startswith("v=dmarc1")]
    if not dmarc:
        results.append(CheckResult("DMARC", False, "no _dmarc TXT record found",
                                   f"Add TXT on _dmarc.{domain}: \"v=DMARC1; p=none; rua=mailto:dmarc@{domain}\""))
    else:
        rec = dmarc[0]
        results.append(CheckResult("DMARC", True, rec))
        if "p=none" in rec.replace(" ", ""):
            results.append(CheckResult("DMARC policy", True, "p=none (monitoring). Fine for warmup; tighten to p=quarantine once reports are clean."))

    selectors = dkim_selectors or COMMON_DKIM_SELECTORS
    found = [s for s in selectors if _has_any(f"{s}._domainkey.{domain}", "TXT") or _has_any(f"{s}._domainkey.{domain}", "CNAME")]
    if found:
        results.append(CheckResult("DKIM", True, f"selector(s) published: {', '.join(found)}"))
    else:
        results.append(CheckResult("DKIM", False, f"no DKIM selector found (probed: {', '.join(selectors)})",
                                   "Enable DKIM signing in your provider console and publish the record it generates."))

    if _has_any(domain, "MX"):
        results.append(CheckResult("MX", True, "MX records present"))
    else:
        results.append(CheckResult("MX", False, "no MX records — the domain cannot receive replies or warmup mail",
                                   "Publish your provider's MX records."))

    return results
