# warmupinbox

Automate email domain warmup so your mail lands in the inbox, not spam.

`warmupinbox` automates the four pieces of a warmup workflow that can be
automated, for **mailboxes you own**:

1. **Lookalike domains** — suggest and availability-check burner domains so
   cold outreach never touches your main brand domain.
2. **DNS records** — generate paste-ready SPF / DMARC / MX records for your
   provider and verify live DNS (SPF, DKIM, DMARC, MX) with concrete fixes.
3. **Ramp schedule** — compute how many mailboxes you need for a volume
   target and the week-by-week per-mailbox send caps.
4. **Warmup engine** — exchange natural-looking email between your own
   mailboxes over SMTP/IMAP, rescue anything that lands in spam back to the
   inbox, mark it read, and reply to a fraction of it — the engagement
   signals mailbox providers reward. Ramp caps are enforced automatically
   from each mailbox's start date.

## Install

```bash
pip install -e .
```

## Quick start

```bash
# 1. Pick burner domains for your brand
warmupinbox domains suggest acme --check

# 2. After buying a domain, get the DNS records to paste in
warmupinbox dns generate getacme.com --provider google

# 3. Verify DNS is correct before sending anything
warmupinbox dns check getacme.com

# 4. See the ramp plan for your volume target
warmupinbox schedule --target 1000
```

## Running the warmup engine

Copy `accounts.example.yaml` to `accounts.yaml`, add **your own** mailboxes,
and export each mailbox password as the environment variable named in its
`password_env` (for Gmail/Google Workspace use an app password).

```bash
export WARMUP_PW_ALEX="app-password-here"
export WARMUP_PW_SAM="app-password-here"

warmupinbox warmup run --dry-run   # preview
warmupinbox warmup run             # one cycle: send, rescue, reply
warmupinbox warmup status          # per-mailbox ramp position and usage
```

Each `warmup run` invocation is one cycle. Schedule it a few times a day at
human-like hours, e.g. with cron:

```cron
# weekdays at 9:12, 11:47, 14:23, 16:38
12 9 * * 1-5   cd /path/to/warmupinbox && warmupinbox warmup run
47 11 * * 1-5  cd /path/to/warmupinbox && warmupinbox warmup run
23 14 * * 1-5  cd /path/to/warmupinbox && warmupinbox warmup run
38 16 * * 1-5  cd /path/to/warmupinbox && warmupinbox warmup run
```

Daily caps are enforced per mailbox from its `start_date` (default ramp:
5/day in week 1, +8/week, capped at 40), so extra cron firings are safe —
the engine stops sending when a mailbox hits its cap.

## Notes and limits

- Only add mailboxes you own and control. The engine exchanges mail inside
  your own fleet; it does not email third parties.
- Keep the fleet on 2–3 mailboxes per domain and never point this at your
  primary brand domain.
- Warmup complements — never replaces — clean lists (<2% bounces), real
  engagement, and monitoring in Google Postmaster Tools. Note that
  automated warmup traffic is against some providers' terms of service
  (including Gmail's), so use judgement on volume and providers.

## Development

```bash
pip install -e . pytest
pytest
```
