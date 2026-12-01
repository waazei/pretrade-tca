"""Bảo mật lúc chạy: che bí mật trong log, ghi file token riêng tư, thử lại có giới hạn khi SSI lỗi tạm thời.

- redact():               thay API key/secret đã đăng ký, JWT, 'Bearer …', 'access_token=…' bằng '***'.
- install_log_redaction(): mọi bản ghi logging (kể cả từ SDK) được che trước khi in/ghi file.
- write_private():        ghi file nguyên tử (file tạm rồi os.replace) và đặt quyền chỉ chủ sở hữu đọc/ghi.
- with_retry():           thử lại tối đa N lần với độ trễ tăng dần khi gặp 429 / 5xx / mất mạng / hết thời gian chờ;
                          tôn trọng Retry-After nếu server gửi; KHÔNG thử lại lỗi xác thực hay lỗi dữ liệu.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")
MASK = "***"

_secrets: set[str] = set()
_lock = threading.Lock()
_installed = False

_PATTERNS = (
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),            # JWT
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)((?:access_?token|refresh_?token|api_?secret|api_?key|secret|password)"
               r"[\"']?\s*[:=]\s*[\"']?)[^\"'\s,;}&]{4,}"),
)


def register_secret(*values: str | None) -> None:
    """Đăng ký giá trị cần che (chỉ nhận chuỗi đủ dài để tránh che nhầm chữ thường)."""
    with _lock:
        for v in values:
            if v and len(v) >= 6:
                _secrets.add(v)


def redact(text: object) -> str:
    s = str(text)
    for v in sorted(_secrets, key=len, reverse=True):
        s = s.replace(v, MASK)
    s = _PATTERNS[0].sub(MASK, s)
    s = _PATTERNS[1].sub(lambda m: m.group(1) + MASK, s)
    s = _PATTERNS[2].sub(lambda m: m.group(1) + MASK, s)
    return s


def install_log_redaction() -> None:
    """Che bí mật trong MỌI bản ghi logging của tiến trình (gắn một lần, không phụ thuộc cấu hình handler)."""
    global _installed
    with _lock:
        if _installed:
            return
        base = logging.getLogRecordFactory()

        def factory(*args, **kwargs):
            rec = base(*args, **kwargs)
            try:
                msg = rec.getMessage()
            except Exception:  # noqa: BLE001 — định dạng hỏng: giữ nguyên để logging tự báo
                return rec
            clean = redact(msg)
            if clean != msg:
                rec.msg, rec.args = clean, ()
            return rec

        logging.setLogRecordFactory(factory)
        _installed = True


def write_private(path: Path, text: str) -> None:
    """Ghi nguyên tử, quyền 0600 (Windows: chỉ đặt được cờ chỉ-đọc, thư mục người dùng đã riêng tư)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        try:
            os.chmod(tmp, 0o600)
        except OSError:  # pragma: no cover — hệ thống tệp không hỗ trợ
            pass
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


_TRANSIENT = ("429", "too many", "rate limit", "timeout", "timed out", "connection", "temporarily",
              "502", "503", "504", "service unavailable", "bad gateway", "reset by peer")
_AUTH = ("401", "403", "token expired", "tokenexpired", "unauthorized", "forbidden")


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    msg = str(exc).lower()
    if any(a in msg for a in _AUTH):
        return False
    return any(t in msg for t in _TRANSIENT)


def _retry_after(exc: BaseException) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) or {}
    try:
        v = headers.get("Retry-After") or headers.get("retry-after")
        return float(v) if v is not None else None
    except (TypeError, ValueError, AttributeError):
        return None


def with_retry(fn: Callable[[], T], *, tries: int = 3, base_delay: float = 1.0, max_delay: float = 10.0,
               what: str = "SSI", sleep: Callable[[float], None] = time.sleep,
               log: logging.Logger | None = None) -> T:
    """Gọi fn(); lỗi tạm thời → chờ base·2^(n-1) giây (hoặc Retry-After, tối đa max_delay) rồi thử lại.
    Hết số lần thử, hoặc lỗi không tạm thời → ném lại lỗi gốc."""
    log = log or logging.getLogger(__name__)
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if attempt >= tries or not is_transient(exc):
                raise
            delay = min(max_delay, _retry_after(exc) or base_delay * 2 ** (attempt - 1))
            log.warning("%s lỗi tạm thời (lần %d/%d): %s — thử lại sau %.1f giây.",
                        what, attempt, tries, redact(exc), delay)
            sleep(delay)
    raise RuntimeError("unreachable")  # pragma: no cover
