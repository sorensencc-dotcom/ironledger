"""Unit tests for scripts/sweep_receipts.py and scripts/ingest_receipts.py."""

from __future__ import annotations

import imaplib
import importlib.util
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str):
    path = REPO_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resolve_app_password_non_interactive_returns_none(monkeypatch):
    sweep = _load_script("sweep_receipts.py")
    monkeypatch.setattr(sweep, "keyring", None)
    fake_stdin = MagicMock()
    fake_stdin.isatty.return_value = False
    monkeypatch.setattr(sys, "stdin", fake_stdin)

    called = False

    def fail_getpass(_prompt: str) -> str:
        nonlocal called
        called = True
        return "should-not-run"

    monkeypatch.setattr(sweep.getpass, "getpass", fail_getpass)
    assert sweep.resolve_app_password(None, "user@example.com") is None
    assert not called


def test_resolve_app_password_keyring_fallback(monkeypatch):
    sweep = _load_script("sweep_receipts.py")
    fake_keyring = MagicMock()
    fake_keyring.get_password.return_value = "abcd efgh ijkl mnop"
    monkeypatch.setattr(sweep, "keyring", fake_keyring)

    assert sweep.resolve_app_password(None, "user@example.com") == "abcdefghijklmnop"
    fake_keyring.get_password.assert_called_once_with("ironledger", "gmail_app_password")


def test_connect_imap_auth_failure_does_not_retry(monkeypatch):
    sweep = _load_script("sweep_receipts.py")
    attempts = 0

    class FakeIMAP:
        def __init__(self, *_args, **_kwargs):
            nonlocal attempts
            attempts += 1

        def login(self, _user: str, _pw: str):
            raise imaplib.IMAP4.error("b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'")

    monkeypatch.setattr(sweep.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(sweep.time, "sleep", lambda _s: None)

    with pytest.raises(PermissionError, match="Rotate GMAIL_APP_PASSWORD"):
        sweep.connect_imap("user@example.com", "badpw", timeout=5.0, retries=3)

    assert attempts == 1


def test_connect_imap_retries_transient_oserror(monkeypatch):
    sweep = _load_script("sweep_receipts.py")
    attempts = 0

    class FakeIMAP:
        def __init__(self, *_args, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise OSError("temporary DNS failure")

        def login(self, _user: str, _pw: str):
            return ("OK", [b"Logged in"])

    monkeypatch.setattr(sweep.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(sweep.time, "sleep", lambda _s: None)

    mail = sweep.connect_imap("user@example.com", "goodpw", timeout=5.0, retries=3)
    assert isinstance(mail, FakeIMAP)
    assert attempts == 3


def test_sweep_main_auth_failure_exits_1_with_stderr(monkeypatch, capsys):
    sweep = _load_script("sweep_receipts.py")
    monkeypatch.setattr(sys, "argv", ["sweep_receipts.py", "--user", "u@example.com", "--password", "bad"])

    def fail_connect(*_args, **_kwargs):
        raise PermissionError("IMAP authentication failed for u@example.com: invalid")

    monkeypatch.setattr(sweep, "connect_imap", fail_connect)

    rc = sweep.main()
    captured = capsys.readouterr()
    assert rc == 1
    assert "IMAP authentication failed" in captured.err


def test_sweep_main_atomic_write_and_label_store(monkeypatch, tmp_path, capsys):
    sweep = _load_script("sweep_receipts.py")
    raw_eml = (
        b"From: Store <receipts@example.com>\r\n"
        b"Subject: Your Receipt\r\n"
        b"Date: Tue, 15 Dec 2026 10:00:00 +0000\r\n"
        b"\r\n"
        b"Total: $10.00\r\n"
    )

    fake_mail = MagicMock()
    fake_mail.select.return_value = ("OK", [b"1"])
    fake_mail.uid.side_effect = [
        ("OK", [b"101"]),
        ("OK", [(b"101 (RFC822 {10})", raw_eml)]),
        ("OK", [b""]),
    ]

    monkeypatch.setattr(sweep, "connect_imap", lambda *_a, **_kw: fake_mail)
    monkeypatch.setattr(
        sys,
        "argv",
        ["sweep_receipts.py", "--user", "u@example.com", "--password", "pw", "--out-dir", str(tmp_path)],
    )

    rc = sweep.main()
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    saved_files = list(tmp_path.glob("*_101.eml"))
    assert len(saved_files) == 1
    assert saved_files[0].read_bytes() == raw_eml
    assert not list(tmp_path.glob(".*.tmp"))


def test_ingest_parse_skip_logs_to_stdout_not_stderr(monkeypatch, tmp_path, capsys):
    ingest = _load_script("ingest_receipts.py")
    (tmp_path / "bad.eml").write_text("not a receipt", encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        ["ingest_receipts.py", "--receipts-dir", str(tmp_path), "--dry-run"],
    )

    rc = ingest.main()
    captured = capsys.readouterr()
    assert rc == 0
    assert "Parse skip bad.eml" in captured.out
    assert captured.err == ""
