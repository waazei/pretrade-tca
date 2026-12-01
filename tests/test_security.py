"""F12 — che bí mật trong log, file token riêng tư, thử lại có giới hạn."""
import json
import logging
import os
import stat
import sys

import pytest

from data.storage import Storage
from ssi_api.client import _save_token
from ssi_api.security import (install_log_redaction, is_transient, redact, register_secret, with_retry,
                              write_private)

FAKE_KEY, FAKE_SECRET = "fakeKey_ABC123xyz", "fakeSecret_9876543210"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0dXNlciJ9.c2lnbmF0dXJlX2Zha2VfMTIz"


def test_redact_registered_and_patterns():
    register_secret(FAKE_KEY, FAKE_SECRET, "abc")              # chuỗi quá ngắn không được đăng ký
    s = redact(f"key={FAKE_KEY} sec {FAKE_SECRET} Authorization: Bearer {JWT} access_token=zzzz9999 abc")
    assert FAKE_KEY not in s and FAKE_SECRET not in s and JWT not in s and "zzzz9999" not in s
    assert s.endswith("abc")


def test_log_records_are_redacted(caplog):
    register_secret(FAKE_SECRET)
    install_log_redaction()
    with caplog.at_level(logging.WARNING):
        logging.getLogger("ssi_sdk.fake").warning("lỗi đăng nhập với secret %s", FAKE_SECRET)
    assert FAKE_SECRET not in caplog.text and "***" in caplog.text


def test_log_event_in_db_is_redacted(tmp_path):
    register_secret(FAKE_KEY)
    st = Storage(tmp_path / "t.db")
    st.log_event("history_error", f"401 với key {FAKE_KEY}")
    detail = st._read("SELECT detail FROM collector_log")["detail"].iloc[0]
    assert FAKE_KEY not in detail


def test_token_file_private_and_atomic(tmp_path):
    from dataclasses import make_dataclass
    Token = make_dataclass("Token", [("access_token", str), ("refresh_token", str), ("expires_at", float)])
    p = tmp_path / "storage" / "token.json"
    _save_token(p, Token(JWT, "refresh_SECRET_value_123", 0.0), True)
    assert json.loads(p.read_text(encoding="utf-8"))["otp"] is True
    assert not list(p.parent.glob(".token.json.*.tmp"))       # không để lại file tạm
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert "refresh_SECRET_value_123" not in redact("refresh_SECRET_value_123")


def test_write_private_overwrites(tmp_path):
    p = tmp_path / "a.json"
    write_private(p, "1")
    write_private(p, "2")
    assert p.read_text(encoding="utf-8") == "2"


@pytest.mark.parametrize("exc,transient", [
    (Exception("HTTP 429 Too Many Requests"), True), (TimeoutError("read timed out"), True),
    (ConnectionError("reset"), True), (Exception("503 Service Unavailable"), True),
    (Exception("401 Unauthorized"), False), (Exception("token expired"), False), (ValueError("bad symbol"), False),
])
def test_is_transient(exc, transient):
    assert is_transient(exc) is transient


def test_retry_then_success_with_backoff():
    calls, waits = [], []

    def fn():
        calls.append(1)
        if len(calls) < 3:
            raise Exception("429 Too Many Requests")
        return "ok"
    assert with_retry(fn, tries=3, base_delay=1, sleep=waits.append) == "ok"
    assert waits == [1, 2]


def test_retry_is_bounded_and_skips_auth_errors():
    waits = []
    with pytest.raises(Exception, match="503"):
        with_retry(lambda: (_ for _ in ()).throw(Exception("503")), tries=3, sleep=waits.append)
    assert len(waits) == 2                                       # 3 lần thử, không vô hạn
    waits.clear()
    with pytest.raises(Exception, match="401"):
        with_retry(lambda: (_ for _ in ()).throw(Exception("401")), tries=3, sleep=waits.append)
    assert waits == []                                           # lỗi xác thực: không thử lại


def test_retry_after_header_respected_and_capped():
    class Resp:
        headers = {"Retry-After": "30"}

    class E(Exception):
        response = Resp()
    waits, n = [], []

    def fn():
        n.append(1)
        if len(n) == 1:
            raise E("429")
        return 1
    with_retry(fn, tries=2, max_delay=10, sleep=waits.append)
    assert waits == [10]
