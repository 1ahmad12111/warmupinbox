"""Warmup ramp scheduling.

Encodes the standard cold-email ramp: start small, grow weekly, cap per
mailbox. Used both for human-readable plans (CSV/table) and by the warmup
engine to compute today's send cap for each account.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from datetime import date

DEFAULT_START = 5          # emails/day in week 1
DEFAULT_WEEKLY_STEP = 8    # added per mailbox each week
DEFAULT_CAP = 40           # per-mailbox daily ceiling


@dataclass
class WeekPlan:
    week: int
    per_mailbox: int
    total_per_day: int


def daily_cap(days_since_start: int, start: int = DEFAULT_START,
              weekly_step: int = DEFAULT_WEEKLY_STEP, cap: int = DEFAULT_CAP) -> int:
    """Send cap for a single mailbox N days into its warmup."""
    if days_since_start < 0:
        return 0
    week = days_since_start // 7
    return min(start + week * weekly_step, cap)


def cap_for(start_date: date, today: date | None = None, **kwargs) -> int:
    today = today or date.today()
    return daily_cap((today - start_date).days, **kwargs)


def build_ramp(mailboxes: int, target_daily: int, start: int = DEFAULT_START,
               weekly_step: int = DEFAULT_WEEKLY_STEP, cap: int = DEFAULT_CAP) -> list[WeekPlan]:
    """Week-by-week plan until the fleet reaches target_daily (or the cap)."""
    if mailboxes < 1:
        raise ValueError("mailboxes must be >= 1")
    plan: list[WeekPlan] = []
    week = 0
    while True:
        per = min(start + week * weekly_step, cap)
        total = per * mailboxes
        plan.append(WeekPlan(week + 1, per, total))
        if total >= target_daily or per >= cap:
            break
        week += 1
    return plan


def mailboxes_needed(target_daily: int, cap: int = DEFAULT_CAP) -> int:
    return math.ceil(target_daily / cap)


def ramp_csv(plan: list[WeekPlan]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["week", "emails_per_mailbox_per_day", "fleet_total_per_day"])
    for row in plan:
        w.writerow([row.week, row.per_mailbox, row.total_per_day])
    return buf.getvalue()
