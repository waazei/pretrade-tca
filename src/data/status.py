"""Trạng thái bộ thu realtime cho giao diện (hàm thuần, kiểm thử được).

Heartbeat chỉ chứng tỏ tiến trình còn sống, không chứng tỏ còn dữ liệu: luồng có thể đã chết sau lỗi xác thực
trong khi luồng ghi vẫn đều đặn ghi heartbeat. Vì vậy "đang nhận" đòi hỏi cả hai điều kiện: bộ thu còn sống
VÀ có quote/khớp lệnh mới trong LIVE_SECONDS gần nhất.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

LIVE_SECONDS = 180
FAIL_EVENTS = ("stream_failed", "stream_error")
STOP_EVENTS = ("stop", "stop_timeout")


def collector_state(status: dict, now: datetime) -> tuple[str, str]:
    """→ (mã trạng thái, mô tả). Mã: 'live' | 'idle' | 'stopped' | 'failed' | 'none'.

    status: kết quả Storage.status() — cần status['log'] (sự kiện của bộ thu, mới nhất trước) và
    status[quotes|trades]['last_ts']. Các sự kiện không thuộc bộ thu (nếu có) bị bỏ qua.
    """
    lg = status.get("log")
    if lg is None or lg.empty:
        return "none", "Chưa chạy bộ thu realtime"
    lg = lg[~lg["event"].astype(str).str.startswith(("history", "daily_", "spread_", "legacy", "dropped_",
                                                       "realtime_skipped", "vwap"))]
    if lg.empty:
        return "none", "Chưa chạy bộ thu realtime"
    rows = []
    for _, r in lg.iterrows():                 # chỉ xét các sự kiện kể từ lần khởi động gần nhất
        rows.append(r)
        if r["event"] == "start":
            break
    ev = pd.DataFrame(rows)
    last_ts = pd.to_datetime(ev["ts"].iloc[0])
    fail = ev[ev["event"].isin(FAIL_EVENTS)]
    if not fail.empty:
        return "failed", f"Luồng realtime lỗi lúc {pd.to_datetime(fail['ts'].iloc[0]):%H:%M %d/%m}, bộ thu đã dừng"
    stops = ev[ev["event"].isin(STOP_EVENTS)]
    if not stops.empty:
        return "stopped", f"Bộ thu dừng lúc {pd.to_datetime(stops['ts'].iloc[0]):%H:%M %d/%m}"
    if (now - last_ts).total_seconds() >= LIVE_SECONDS:     # không có 'stop' nhưng im lặng → tiến trình đã chết
        return "stopped", f"Bộ thu không phản hồi từ {last_ts:%H:%M %d/%m}"
    msg_ts = [pd.to_datetime(status[t]["last_ts"]) for t in ("quotes", "trades")
              if status.get(t, {}).get("last_ts")]
    newest = max(msg_ts) if msg_ts else None
    if newest is not None and (now - newest).total_seconds() < LIVE_SECONDS:
        return "live", "Đang nhận dữ liệu realtime"
    idle = f"{(now - newest).total_seconds() / 60:.0f} phút" if newest is not None else "từ khi khởi động"
    return "idle", f"Bộ thu đang chạy nhưng chưa có tin mới {idle} (nghỉ trưa hoặc mất kết nối)"
