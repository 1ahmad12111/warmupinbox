"""Command-line interface for warmupinbox."""

from __future__ import annotations

import argparse
import sys

from . import __version__


def cmd_domains_suggest(args) -> int:
    from . import domains

    tlds = args.tlds.split(",") if args.tlds else None
    if args.check:
        results = domains.suggest_and_check(args.brand, tlds, args.limit)
        for c in results:
            mark = {True: "AVAILABLE", False: "taken", None: "unknown"}[c.available]
            print(f"{c.domain:35s} {mark}")
        print("\n'AVAILABLE' = NXDOMAIN; confirm at your registrar before buying.")
    else:
        for d in domains.suggest(args.brand, tlds, args.limit):
            print(d)
    return 0


def cmd_dns_generate(args) -> int:
    from . import dnsrecords

    records = dnsrecords.generate(args.domain, args.provider, args.rua)
    print(f"DNS records for {args.domain} ({dnsrecords.PROVIDERS[args.provider]['label']}):\n")
    for r in records:
        print(f"  {r.rtype:5s} {r.host}")
        print(f"        value: {r.value}")
        if r.note:
            print(f"        note:  {r.note}")
        print()
    return 0


def cmd_dns_check(args) -> int:
    from . import dnsrecords

    selectors = args.selectors.split(",") if args.selectors else None
    results = dnsrecords.check(args.domain, selectors)
    failed = 0
    for r in results:
        mark = "PASS" if r.ok else "FAIL"
        print(f"[{mark}] {r.name}: {r.detail}")
        if not r.ok:
            failed += 1
            if r.fix:
                print(f"       fix: {r.fix}")
    print(f"\n{len(results) - failed}/{len(results)} checks passed on {args.domain}")
    return 1 if failed else 0


def cmd_schedule(args) -> int:
    from . import schedule

    mailboxes = args.mailboxes or schedule.mailboxes_needed(args.target, args.cap)
    plan = schedule.build_ramp(mailboxes, args.target, args.start, args.step, args.cap)
    if args.csv:
        print(schedule.ramp_csv(plan), end="")
        return 0
    print(f"Target: {args.target}/day  ->  {mailboxes} mailbox(es) "
          f"(~{(mailboxes + 2) // 3} domains at 3 mailboxes each)\n")
    print(f"{'Week':>4}  {'Per mailbox/day':>15}  {'Fleet total/day':>15}")
    for row in plan:
        print(f"{row.week:>4}  {row.per_mailbox:>15}  {row.total_per_day:>15}")
    reached = plan[-1].total_per_day >= args.target
    print()
    if reached:
        print(f"Target reached in week {plan[-1].week}.")
    else:
        print(f"Cap of {args.cap}/mailbox tops out at {plan[-1].total_per_day}/day — "
              f"add {schedule.mailboxes_needed(args.target, args.cap) - mailboxes} more mailbox(es) to hit {args.target}.")
    return 0


def cmd_warmup_run(args) -> int:
    from . import config, warmup

    cfg = config.load(args.config)
    log = warmup.run_cycle(cfg, sends_per_account=args.sends, dry_run=args.dry_run)
    for line in log:
        print(line)
    if not log:
        print("nothing to do")
    return 0


def cmd_warmup_status(args) -> int:
    from . import config, warmup

    cfg = config.load(args.config)
    for line in warmup.status(cfg):
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="warmupinbox",
                                description="Automate email domain warmup for mailboxes you own.")
    p.add_argument("--version", action="version", version=f"warmupinbox {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    dom = sub.add_parser("domains", help="lookalike domain tools").add_subparsers(dest="sub", required=True)
    ds = dom.add_parser("suggest", help="suggest lookalike domains for a brand")
    ds.add_argument("brand", help="your brand/company name, e.g. acme")
    ds.add_argument("--tlds", help="comma-separated TLDs (default: com,io,co,net,org)")
    ds.add_argument("--limit", type=int, default=40)
    ds.add_argument("--check", action="store_true", help="check DNS availability of each candidate")
    ds.set_defaults(func=cmd_domains_suggest)

    dns_p = sub.add_parser("dns", help="generate and verify SPF/DKIM/DMARC/MX").add_subparsers(dest="sub", required=True)
    dg = dns_p.add_parser("generate", help="print paste-ready DNS records for a new sending domain")
    dg.add_argument("domain")
    dg.add_argument("--provider", choices=["google", "microsoft", "ses", "zoho"], default="google")
    dg.add_argument("--rua", help="DMARC report address (default dmarc@<domain>)")
    dg.set_defaults(func=cmd_dns_generate)
    dc = dns_p.add_parser("check", help="verify a domain's live DNS records")
    dc.add_argument("domain")
    dc.add_argument("--selectors", help="comma-separated DKIM selectors to probe")
    dc.set_defaults(func=cmd_dns_check)

    sc = sub.add_parser("schedule", help="build a warmup ramp plan")
    sc.add_argument("--target", type=int, required=True, help="target total emails/day")
    sc.add_argument("--mailboxes", type=int, help="number of mailboxes (default: computed from target)")
    sc.add_argument("--start", type=int, default=5, help="week-1 emails/day per mailbox")
    sc.add_argument("--step", type=int, default=8, help="weekly increase per mailbox")
    sc.add_argument("--cap", type=int, default=40, help="per-mailbox daily ceiling")
    sc.add_argument("--csv", action="store_true", help="output CSV instead of a table")
    sc.set_defaults(func=cmd_schedule)

    wu = sub.add_parser("warmup", help="run the warmup engine").add_subparsers(dest="sub", required=True)
    wr = wu.add_parser("run", help="one warmup cycle: send, rescue from spam, reply")
    wr.add_argument("--config", default="accounts.yaml")
    wr.add_argument("--sends", type=int, default=3, help="max new sends per account this cycle")
    wr.add_argument("--dry-run", action="store_true", help="show what would be sent without connecting")
    wr.set_defaults(func=cmd_warmup_run)
    ws = wu.add_parser("status", help="per-account ramp position and today's usage")
    ws.add_argument("--config", default="accounts.yaml")
    ws.set_defaults(func=cmd_warmup_status)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
