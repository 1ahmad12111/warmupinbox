"""Offline tests — no network, no real mailboxes."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from warmupinbox import config, dnsrecords, domains, schedule
from warmupinbox.warmup import State


def test_suggest_generates_unique_domains():
    out = domains.suggest("Acme Corp", limit=30)
    assert len(out) == 30
    assert len(set(out)) == 30
    assert all("." in d and " " not in d for d in out)
    assert any(d.startswith("getacmecorp.") for d in out)


def test_suggest_rejects_empty_brand():
    with pytest.raises(ValueError):
        domains.suggest("   ")


def test_dns_generate_google():
    recs = dnsrecords.generate("getacme.com", "google")
    values = " ".join(r.value for r in recs)
    assert "v=spf1 include:_spf.google.com" in values
    assert "v=DMARC1; p=none" in values
    assert any(r.rtype == "MX" for r in recs)


def test_dns_generate_unknown_provider():
    with pytest.raises(ValueError):
        dnsrecords.generate("x.com", "nope")


def test_daily_cap_ramp():
    assert schedule.daily_cap(0) == 5
    assert schedule.daily_cap(6) == 5
    assert schedule.daily_cap(7) == 13
    assert schedule.daily_cap(70) == 40  # capped
    assert schedule.daily_cap(-1) == 0


def test_build_ramp_reaches_target():
    plan = schedule.build_ramp(mailboxes=30, target_daily=1000)
    assert plan[-1].total_per_day >= 1000
    assert plan[0].per_mailbox == 5
    per = [w.per_mailbox for w in plan]
    assert per == sorted(per)


def test_build_ramp_stops_at_cap_when_target_unreachable():
    plan = schedule.build_ramp(mailboxes=1, target_daily=1000)
    assert plan[-1].per_mailbox == schedule.DEFAULT_CAP
    assert plan[-1].total_per_day < 1000


def test_mailboxes_needed():
    assert schedule.mailboxes_needed(1000, cap=40) == 25
    assert schedule.mailboxes_needed(1, cap=40) == 1


def test_ramp_csv():
    csv_text = schedule.ramp_csv(schedule.build_ramp(2, 50))
    lines = csv_text.strip().splitlines()
    assert lines[0] == "week,emails_per_mailbox_per_day,fleet_total_per_day"
    assert len(lines) > 1


def test_state_counters(tmp_path):
    st = State(tmp_path / "state.json")
    assert st.sent_today("a@x.com") == 0
    st.record_send("a@x.com")
    st.record_send("a@x.com")
    assert st.sent_today("a@x.com") == 2
    # persists across reload
    st2 = State(tmp_path / "state.json")
    assert st2.sent_today("a@x.com") == 2


def test_state_prunes_old_days(tmp_path):
    p = tmp_path / "state.json"
    old_days = {str(date.today() - timedelta(days=i)): {"a@x.com": 1} for i in range(1, 20)}
    p.write_text(json.dumps(old_days))
    st = State(p)
    st.record_send("a@x.com")
    assert len(json.loads(p.read_text())) <= 14


def _write_config(tmp_path: Path, n_accounts: int = 2) -> Path:
    accounts = "\n".join(
        f"""  - email: user{i}@example.com
    smtp_host: smtp.example.com
    imap_host: imap.example.com
    password_env: PW_{i}
    start_date: 2026-07-01"""
        for i in range(n_accounts)
    )
    cfg = tmp_path / "accounts.yaml"
    cfg.write_text(f"accounts:\n{accounts}\nsettings:\n  reply_rate: 0.5\n")
    return cfg


def test_config_load(tmp_path):
    cfg = config.load(_write_config(tmp_path))
    assert len(cfg.accounts) == 2
    assert cfg.settings.reply_rate == 0.5
    assert cfg.accounts[0].username == "user0@example.com"
    assert cfg.accounts[0].start_date == date(2026, 7, 1)


def test_config_requires_two_accounts(tmp_path):
    with pytest.raises(ValueError):
        config.load(_write_config(tmp_path, n_accounts=1))


def test_config_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        config.load(tmp_path / "nope.yaml")


def test_password_env_required(tmp_path, monkeypatch):
    cfg = config.load(_write_config(tmp_path))
    monkeypatch.delenv("PW_0", raising=False)
    with pytest.raises(RuntimeError):
        _ = cfg.accounts[0].password
    monkeypatch.setenv("PW_0", "secret")
    assert cfg.accounts[0].password == "secret"


def test_dry_run_cycle(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = config.load(_write_config(tmp_path, n_accounts=3))
    from warmupinbox.warmup import run_cycle

    log = run_cycle(cfg, sends_per_account=2, dry_run=True)
    assert log
    assert all("would send" in line or "at daily cap" in line for line in log)
