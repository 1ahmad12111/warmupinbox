"""Load and validate the accounts config (accounts.yaml).

Passwords are never stored in the file directly — each account references
an environment variable via `password_env`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml


@dataclass
class Account:
    email: str
    smtp_host: str
    imap_host: str
    password_env: str
    smtp_port: int = 587
    imap_port: int = 993
    username: str = ""       # defaults to email
    start_date: date = field(default_factory=date.today)
    display_name: str = ""

    def __post_init__(self):
        if not self.username:
            self.username = self.email
        if isinstance(self.start_date, str):
            self.start_date = date.fromisoformat(self.start_date)

    @property
    def password(self) -> str:
        pw = os.environ.get(self.password_env, "")
        if not pw:
            raise RuntimeError(f"environment variable {self.password_env} is not set (password for {self.email})")
        return pw


@dataclass
class Settings:
    reply_rate: float = 0.35        # fraction of received warmup mail that gets a reply
    state_file: str = ".warmupinbox-state.json"
    ramp_start: int = 5
    ramp_weekly_step: int = 8
    ramp_cap: int = 40


@dataclass
class Config:
    accounts: list[Account]
    settings: Settings


def load(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Copy accounts.example.yaml to {path} and fill in your mailboxes.")
    data = yaml.safe_load(path.read_text()) or {}
    raw_accounts = data.get("accounts") or []
    if len(raw_accounts) < 2:
        raise ValueError("at least 2 accounts are required — warmup works by exchanging mail between your own mailboxes")
    accounts = [Account(**a) for a in raw_accounts]
    emails = [a.email for a in accounts]
    if len(set(emails)) != len(emails):
        raise ValueError("duplicate account emails in config")
    settings = Settings(**(data.get("settings") or {}))
    return Config(accounts=accounts, settings=settings)
