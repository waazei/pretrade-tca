"""Bộ thu realtime: nhận trade/quote từ SSI v3 → chuẩn hóa → đệm → ghi SQLite theo lô mỗi 2 giây.

Giám sát qua bảng collector_log: start / heartbeat (mỗi 60s) / connection / data_gap / stream_failed /
db_error / stop.

An toàn khi ghi DB lỗi (vd. `database is locked`): một lô chỉ được bỏ khỏi bộ nhớ SAU KHI SQLite commit
thành công; lô lỗi được giữ lại và ghi lại ở lần flush sau. Ghi lại an toàn vì bảng quotes/trades khử trùng
bằng `msg_hash` (INSERT OR IGNORE). Bộ đệm chờ ghi có trần MAX_PENDING mỗi loại; vượt trần thì bỏ tin CŨ NHẤT
và đếm vào `lost` để không tràn RAM khi DB hỏng lâu. Ghi nhật ký cũng có thể lỗi khi DB lỗi, nên mọi lần ghi
nhật ký trong luồng ghi đều được bọc lại: lỗi nhật ký không bao giờ làm chết luồng ghi.
"""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
import traceback
from typing import Callable

from ssi_api.client import StreamFailed, run_stream

from .cleaning import normalize_quote, normalize_trade
from .storage import Storage

log = logging.getLogger(__name__)


class Collector:
    LATE_WARN_SECONDS = 30  # tin cũ hơn 30s so với lúc nhận → đếm "đến muộn"
    STALE_WARN_SECONDS = 120  # không có tin nào 2 phút trong giờ giao dịch → cảnh báo
    MAX_PENDING = 500_000     # trần số tin chờ ghi mỗi loại (~nửa phiên) khi DB lỗi kéo dài

    def __init__(self, storage: Storage, flush_every: float = 2.0):
        self.storage = storage
        self.flush_every = flush_every
        self._buf: dict[str, list[dict]] = {"quote": [], "trade": []}
        self._pending: dict[str, list[dict]] = {"quote": [], "trade": []}   # đã lấy khỏi _buf, chưa commit
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()   # luồng ghi và finalize() không flush cùng lúc
        self._stop = threading.Event()      # dừng luồng ghi DB
        self._halt = threading.Event()      # yêu cầu vòng streaming dừng
        self._final_lock = threading.Lock()
        self._finalized = False
        self.received = 0
        self.dropped = 0
        self.late = 0
        self.written = {"quotes": 0, "trades": 0}
        self.lost = 0                 # tin bị bỏ vì bộ đệm chờ ghi vượt trần
        self.db_failures = 0          # số lần flush lỗi liên tiếp
        self.failed = False           # luồng streaming báo lỗi không tự phục hồi (vd. cần OTP mới)
        self.dropped_by = {"quote": 0, "trade": 0}
        self._samples_logged = {"quote": 0, "trade": 0}
        self._last_msg = time.time()

    # ------------------------------------------------------------ nhận tin
    def handle(self, kind: str, msg: dict) -> None:
        self.received += 1
        self._last_msg = time.time()
        rec = normalize_trade(msg) if kind == "trade" else normalize_quote(msg)
        if rec is None:
            self.dropped += 1
            self.dropped_by[kind] += 1
            if self._samples_logged[kind] < 3:   # lưu vài mẫu tin bị loại để chẩn đoán định dạng
                self._samples_logged[kind] += 1
                try:
                    self.storage.log_event(f"dropped_{kind}", json.dumps(msg, ensure_ascii=False, default=str)[:1500])
                except Exception:  # noqa: BLE001
                    pass
            return
        if rec.pop("late_seconds", 0) > self.LATE_WARN_SECONDS:
            self.late += 1
        with self._lock:
            self._buf[kind].append(rec)

    def _safe_log(self, event: str, detail: str = "") -> None:
        """Ghi collector_log nhưng không bao giờ ném lỗi (DB đang lỗi thì nhật ký cũng có thể lỗi)."""
        try:
            self.storage.log_event(event, detail)
        except Exception as exc:  # noqa: BLE001
            log.error("Không ghi được nhật ký %s: %s", event, exc)

    @property
    def pending(self) -> int:
        return len(self._pending["quote"]) + len(self._pending["trade"])

    def flush(self) -> None:
        """Ghi bộ đệm vào DB. Ném lỗi nếu ghi thất bại; phần chưa commit được giữ lại cho lần sau."""
        with self._flush_lock:
            with self._lock:
                for kind in ("quote", "trade"):
                    self._pending[kind].extend(self._buf[kind])
                self._buf = {"quote": [], "trade": []}
            for kind in ("quote", "trade"):
                extra = len(self._pending[kind]) - self.MAX_PENDING
                if extra > 0:   # DB lỗi quá lâu: bỏ tin cũ nhất, giữ tin mới (đáng giá hơn cho phần còn lại của phiên)
                    del self._pending[kind][:extra]
                    self.lost += extra
            # Mỗi bảng ghi trong một transaction: hoặc commit cả lô, hoặc không dòng nào → chỉ xóa lô SAU commit.
            if self._pending["quote"]:
                self.written["quotes"] += self.storage.insert_quotes(self._pending["quote"])
                self._pending["quote"] = []
            if self._pending["trade"]:
                self.written["trades"] += self.storage.insert_trades(self._pending["trade"])
                self._pending["trade"] = []

    def _flush_once(self) -> None:
        try:
            self.flush()
        except Exception as exc:  # noqa: BLE001
            self.db_failures += 1
            log.error("Ghi DB lỗi (lần %d, đang giữ %d tin chờ ghi lại): %s", self.db_failures, self.pending, exc)
            self._safe_log("db_error", f"{exc} | pending={self.pending} lost={self.lost}")
        else:
            if self.db_failures:
                log.info("Ghi DB đã phục hồi sau %d lần lỗi.", self.db_failures)
                self._safe_log("db_recovered", f"after={self.db_failures} lost={self.lost}")
            self.db_failures = 0

    def _flush_loop(self) -> None:
        last_report = time.time()
        while not self._stop.is_set():
            time.sleep(self.flush_every)
            self._flush_once()
            if time.time() - last_report >= 60:
                last_report = time.time()
                idle = time.time() - self._last_msg
                msg = (f"received={self.received} written={self.written} dropped={self.dropped_by} "
                       f"late={self.late} pending={self.pending} lost={self.lost} idle={idle:.0f}s")
                if idle > self.STALE_WARN_SECONDS:
                    log.warning("Không nhận được tin %.0fs — kiểm tra kết nối/giờ giao dịch", idle)
                log.info(msg)
                self._safe_log("heartbeat", msg)

    # ------------------------------------------------------------ chạy
    def request_stop(self) -> None:
        """Yêu cầu vòng streaming dừng (gọi từ luồng khác)."""
        self._halt.set()

    def finalize(self) -> None:
        """Dừng luồng ghi, ghi nốt bộ đệm, ghi sự kiện stop. Gọi nhiều lần/từ nhiều luồng vẫn an toàn."""
        with self._final_lock:
            if self._finalized:
                return
            self._finalized = True
            self._stop.set()
            for attempt in range(3):          # khi dừng: thử ghi nốt vài lần trước khi chấp nhận mất
                try:
                    self.flush()
                    break
                except Exception as exc:  # noqa: BLE001
                    log.error("Ghi DB lỗi khi dừng (lần %d): %s", attempt + 1, exc)
                    self._safe_log("db_error", f"finalize: {exc} | pending={self.pending}")
                    time.sleep(1.0)
            summary = (f"received={self.received} written={self.written} dropped={self.dropped} late={self.late} "
                       f"unsaved={self.pending} lost={self.lost} failed={self.failed}")
            self._safe_log("stop", summary)
            log.info("Đã dừng. %s", summary)

    def run(self, auth, symbols: list[str], until: Callable[[], bool], token_path=None) -> None:
        self._safe_log("start", f"symbols={symbols}")
        flusher = threading.Thread(target=self._flush_loop, daemon=True, name="collector-flush")
        flusher.start()
        try:
            run_stream(auth, symbols, self.handle, until, on_event=self._safe_log, token_path=token_path,
                       stop=self._halt)
        except KeyboardInterrupt:
            log.info("Dừng theo yêu cầu người dùng.")
        except StreamFailed as exc:
            # SDK đã bỏ cuộc (vd. phiên cần OTP mới): không treo chờ tới giờ đóng cửa với kết nối chết.
            self.failed = True
            log.error("Luồng realtime dừng hẳn, không tự kết nối lại được: %s", exc)
            self._safe_log("stream_failed", str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed = True
            log.exception("Streaming lỗi: %s", exc)
            self._safe_log("stream_error", str(exc))
        finally:
            self.finalize()


def thread_stacks() -> str:
    """Stack hiện tại của mọi luồng (để chẩn đoán khi một luồng bị treo)."""
    names = {t.ident: t.name for t in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():  # noqa: SLF001
        parts.append(f"--- luồng {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(parts)


def run_supervised(collector: Collector, auth, symbols: list[str], until: Callable[[], bool],
                   token_path=None, poll_s: float = 30.0, grace_s: float = 90.0) -> bool:
    """Chạy collector.run trong luồng riêng; luồng gọi tự canh giờ dừng.

    Khi until() đúng: yêu cầu dừng, chờ tối đa grace_s giây. Nếu luồng thu vẫn treo thì ghi stack
    vào log, tự ghi nốt dữ liệu đệm và trả về — bước sau đóng cửa không bao giờ bị chặn.
    Trả về True nếu bộ thu dừng gọn.
    """
    worker = threading.Thread(target=collector.run, args=(auth, symbols, until),
                              kwargs={"token_path": token_path}, daemon=True, name="collector")
    worker.start()
    try:
        while worker.is_alive() and not until():
            worker.join(timeout=poll_s)
    except KeyboardInterrupt:
        log.info("Dừng theo yêu cầu người dùng.")
    collector.request_stop()
    worker.join(timeout=grace_s)
    if not worker.is_alive():
        return True
    log.error("Bộ thu không dừng sau %.0fs — bỏ qua luồng treo, chuyển sang bước sau đóng cửa.\n%s",
              grace_s, thread_stacks())
    collector._safe_log("stop_timeout", f"grace_s={grace_s}")
    collector.finalize()
    return False
