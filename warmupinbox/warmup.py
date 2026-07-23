"""The warmup engine.

Exchanges email between mailboxes YOU own to build sender reputation:

1. Sends a small number of natural-looking emails between your accounts,
   respecting each account's ramp cap for the day (see schedule.py).
2. On the receiving side, finds warmup mail (tagged with a hidden header),
   rescues any that landed in spam/junk back to the inbox, and marks it read.
3. Replies to a configurable fraction of received warmup mail — replies are
   the strongest positive reputation signal.

Designed to run once per invocation (`warmupinbox warmup run`) from cron or
a scheduler, at human-like times. State (sends per account per day) is kept
in a local JSON file so caps survive restarts.
"""

from __future__ import annotations

import email
import email.utils
import imaplib
import json
import random
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from pathlib import Path

from .config import Account, Config
from .schedule import cap_for

WARMUP_HEADER = "X-Warmupinbox"

SUBJECTS = [
    "Quick question about the timeline",
    "Following up from earlier",
    "Notes from this week",
    "Thoughts on the proposal?",
    "Scheduling for next week",
    "That article I mentioned",
    "Quick sync tomorrow?",
    "Update on the project",
]

BODIES = [
    "Hey,\n\nJust wanted to follow up on what we discussed. Let me know when you have a minute this week.\n\nThanks!",
    "Hi,\n\nSharing a quick update — things are moving along well on our side. Happy to walk you through the details.\n\nBest",
    "Hello,\n\nDo you have time for a short call tomorrow or Thursday? Would love to get your thoughts.\n\nCheers",
    "Hey,\n\nThanks for the notes earlier. I went through them and left a couple of comments — nothing major.\n\nTalk soon",
    "Hi,\n\nCircling back on this. No rush, but wanted to keep it on your radar before the end of the week.\n\nThanks",
]

REPLIES = [
    "Thanks for the note — sounds good on my end. Let's do that.",
    "Got it, appreciate the update. I'll take a look and get back to you.",
    "Works for me. Thursday afternoon is best if that suits you.",
    "Thanks! I read through it — looks solid. A couple of small thoughts when we talk.",
]

SPAM_FOLDERS = ["Junk", "Spam", "[Gmail]/Spam", "Junk Email", "INBOX.Junk", "INBOX.Spam"]


class State:
    """Per-day send counters, persisted to JSON."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data: dict = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text())
            except json.JSONDecodeError:
                self.data = {}

    def sent_today(self, account_email: str) -> int:
        return self.data.get(str(date.today()), {}).get(account_email, 0)

    def record_send(self, account_email: str) -> None:
        day = str(date.today())
        self.data.setdefault(day, {})
        self.data[day][account_email] = self.data[day].get(account_email, 0) + 1
        # keep only the last 14 days
        for old in sorted(self.data)[:-14]:
            del self.data[old]
        self.path.write_text(json.dumps(self.data, indent=1))


def _send(sender: Account, recipient: Account, subject: str, body: str,
          in_reply_to: str | None = None) -> str:
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((sender.display_name or sender.email.split("@")[0], sender.email))
    msg["To"] = recipient.email
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=sender.email.split("@")[1])
    msg[WARMUP_HEADER] = "1"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)

    ctx = ssl.create_default_context()
    if sender.smtp_port == 465:
        with smtplib.SMTP_SSL(sender.smtp_host, sender.smtp_port, context=ctx, timeout=30) as s:
            s.login(sender.username, sender.password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(sender.smtp_host, sender.smtp_port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(sender.username, sender.password)
            s.send_message(msg)
    return msg["Message-ID"]


def _connect_imap(account: Account) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(account.imap_host, account.imap_port,
                             ssl_context=ssl.create_default_context())
    conn.login(account.username, account.password)
    return conn


def _search_warmup(conn: imaplib.IMAP4_SSL) -> list[bytes]:
    typ, data = conn.search(None, f'(UNSEEN HEADER {WARMUP_HEADER} "1")')
    if typ != "OK" or not data or not data[0]:
        return []
    return data[0].split()


def rescue_from_spam(conn: imaplib.IMAP4_SSL, log: list[str], account_email: str) -> int:
    """Move warmup mail out of spam/junk folders back into INBOX."""
    rescued = 0
    for folder in SPAM_FOLDERS:
        try:
            typ, _ = conn.select(f'"{folder}"')
        except imaplib.IMAP4.error:
            continue
        if typ != "OK":
            continue
        for num in _search_warmup(conn):
            typ, _ = conn.copy(num, "INBOX")
            if typ == "OK":
                conn.store(num, "+FLAGS", "\\Deleted")
                rescued += 1
        conn.expunge()
    if rescued:
        log.append(f"[{account_email}] rescued {rescued} warmup email(s) from spam")
    return rescued


def process_inbox(conn: imaplib.IMAP4_SSL, account: Account, peers: dict[str, Account],
                  reply_rate: float, state: State, log: list[str],
                  ramp_kwargs: dict) -> None:
    """Mark warmup mail read and reply to a fraction of it."""
    typ, _ = conn.select("INBOX")
    if typ != "OK":
        return
    for num in _search_warmup(conn):
        typ, data = conn.fetch(num, "(RFC822)")
        if typ != "OK" or not data or data[0] is None:
            continue
        msg = email.message_from_bytes(data[0][1])
        conn.store(num, "+FLAGS", "\\Seen")
        sender_addr = email.utils.parseaddr(msg.get("From", ""))[1]
        is_reply = bool(msg.get("In-Reply-To"))
        peer = peers.get(sender_addr)
        # Reply only to fresh warmup mail (not to replies), within our own cap.
        if peer and not is_reply and random.random() < reply_rate:
            cap = cap_for(account.start_date, **ramp_kwargs)
            if state.sent_today(account.email) < cap:
                subject = msg.get("Subject", "")
                if not subject.lower().startswith("re:"):
                    subject = f"Re: {subject}"
                try:
                    _send(account, peer, subject, random.choice(REPLIES),
                          in_reply_to=msg.get("Message-ID"))
                    state.record_send(account.email)
                    log.append(f"[{account.email}] replied to {peer.email}")
                except Exception as e:
                    log.append(f"[{account.email}] reply to {peer.email} FAILED: {e}")


def run_cycle(cfg: Config, sends_per_account: int = 3, dry_run: bool = False) -> list[str]:
    """One warmup pass: send, rescue, reply. Returns a log of actions."""
    log: list[str] = []
    st = cfg.settings
    state = State(st.state_file)
    ramp_kwargs = dict(start=st.ramp_start, weekly_step=st.ramp_weekly_step, cap=st.ramp_cap)
    peers = {a.email: a for a in cfg.accounts}

    # 1. Outbound warmup sends
    for sender in cfg.accounts:
        cap = cap_for(sender.start_date, **ramp_kwargs)
        budget = max(0, cap - state.sent_today(sender.email))
        n = min(sends_per_account, budget)
        if n == 0:
            log.append(f"[{sender.email}] at daily cap ({cap}), skipping sends")
            continue
        targets = random.sample([a for a in cfg.accounts if a.email != sender.email],
                                k=min(n, len(cfg.accounts) - 1))
        for recipient in targets:
            if dry_run:
                log.append(f"[{sender.email}] would send to {recipient.email} (cap {cap})")
                continue
            try:
                _send(sender, recipient, random.choice(SUBJECTS), random.choice(BODIES))
                state.record_send(sender.email)
                log.append(f"[{sender.email}] sent warmup email to {recipient.email}")
            except Exception as e:
                log.append(f"[{sender.email}] send to {recipient.email} FAILED: {e}")

    if dry_run:
        return log

    # 2. Inbound: rescue from spam, mark read, reply
    for account in cfg.accounts:
        try:
            conn = _connect_imap(account)
        except Exception as e:
            log.append(f"[{account.email}] IMAP connect FAILED: {e}")
            continue
        try:
            rescue_from_spam(conn, log, account.email)
            process_inbox(conn, account, peers, st.reply_rate, state, log, ramp_kwargs)
        except Exception as e:
            log.append(f"[{account.email}] inbox processing FAILED: {e}")
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    return log


def status(cfg: Config) -> list[str]:
    """Per-account ramp position and today's usage."""
    st = cfg.settings
    state = State(st.state_file)
    ramp_kwargs = dict(start=st.ramp_start, weekly_step=st.ramp_weekly_step, cap=st.ramp_cap)
    lines = []
    for a in cfg.accounts:
        days = (date.today() - a.start_date).days
        cap = cap_for(a.start_date, **ramp_kwargs)
        sent = state.sent_today(a.email)
        lines.append(f"{a.email}: day {days} of warmup, sent {sent}/{cap} today")
    return lines
