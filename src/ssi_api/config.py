"""Cấu hình — đọc từ file .env ở gốc dự án. Không có bí mật nào trong mã nguồn."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

VN_TZ = "Asia/Ho_Chi_Minh"
DB_PATH = PROJECT_ROOT / "storage" / "market.db"
UNIVERSE_PATH = PROJECT_ROOT / "data_sample" / "universe.json"  # rổ mã đã chốt (đưa lên git)
TOKEN_PATH = PROJECT_ROOT / "storage" / "token.json"           # phiên đăng nhập đã lưu (KHÔNG đưa lên git)
SPREAD_CAL_PATH = PROJECT_ROOT / "storage" / "spread_calibration.json"
LOG_DIR = PROJECT_ROOT / "logs"
DEFAULT_SYMBOLS = "VN30,DGC,PNJ,GMD,VCI,HAH,DBC,CEO,DXG,KBC,VHC,ANV,FRT,HSG,NKG,PVS,SHS,IDC,MBS,PVI"
REST_RATE_LIMIT = 4  # yêu cầu/giây — thấp hơn ngưỡng 5 req/s của đề


@dataclass
class Settings:
    api_key: str = field(default_factory=lambda: os.getenv("SSI_API_KEY", "").strip())
    api_secret: str = field(default_factory=lambda: os.getenv("SSI_API_SECRET", "").strip())
    # Mã lẻ (3 chữ cái) và/hoặc tên rổ chỉ số (VN30, HNX30…); xem ssi_api.client.resolve_universe
    symbol_tokens: list[str] = field(default_factory=lambda: [
        s.strip().upper() for s in os.getenv("SYMBOLS", DEFAULT_SYMBOLS).split(",") if s.strip()
    ])
    db_path: Path = DB_PATH
    universe_path: Path = UNIVERSE_PATH

    @property
    def has_credentials(self) -> bool:
        return bool(self.api_key and self.api_secret)


def get_settings() -> Settings:
    return Settings()
