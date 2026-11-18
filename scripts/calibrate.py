"""Hiệu chuẩn & kiểm chứng; in kết quả + lưu CSV bằng chứng vào report/evidence/:
1. Spread ước lượng (từ nến) so với spread thật (sổ lệnh) → sai số + hệ số hiệu chỉnh (app tự dùng)
2. Hệ số k của luật căn bậc hai + walk-forward ngoài mẫu
3. Giá trị của chia lệnh: rải theo lịch VWAP vs dồn lệnh, so với VWAP ngày & VWAP chính thức SSI

Chạy: python scripts/calibrate.py   (sau khi đã có dữ liệu trong storage/market.db)
"""
import _bootstrap  # noqa: F401
from _bootstrap import ROOT

import pandas as pd

from analytics.calibration import calibrate
from analytics.evaluation import schedule_value_test, summarize_schedule_test, walk_forward_k
from analytics.spread_model import accuracy_table, fit_calibration, load_boards, paired_observations, update_spread_daily
from data.storage import Storage
from ssi_api.config import SPREAD_CAL_PATH, get_settings


def main() -> None:
    settings = get_settings()
    storage = Storage(settings.db_path)
    symbols = storage.symbols()
    out_dir = ROOT / "report" / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 200)

    # 1. Spread
    update_spread_daily(storage, symbols, load_boards(settings.universe_path))
    pairs = paired_observations(storage)
    cal = fit_calibration(storage, symbols, pairs)
    SPREAD_CAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    SPREAD_CAL_PATH.write_text(cal.to_json(), encoding="utf-8")
    (out_dir / "spread_calibration.json").write_text(cal.to_json(), encoding="utf-8")
    if pairs.empty:
        print("[spread] Chưa có phiên nào đủ sổ lệnh thật để kiểm chứng — app dùng ước lượng ×1.00.")
    else:
        acc = accuracy_table(pairs)
        pairs.to_csv(out_dir / "spread_pairs.csv", index=False)
        acc.to_csv(out_dir / "spread_accuracy.csv", index=False)
        print(f"[spread] {len(pairs)} cặp (mã×ngày) có cả spread thật và ước lượng:")
        print(acc.round(2).to_string(index=False))
        print(f"[spread] hệ số hiệu chỉnh thật/ước lượng: { {k: round(v, 2) for k, v in cal.factors.items()} }")

    calib, obs = calibrate(storage, symbols)
    print(f"[k] OLS = {calib.k_ols:.3f} | median = {calib.k_median:.3f} | n = {calib.n_obs} | R² = {calib.r2:.3f}")
    obs.to_csv(out_dir / "calibration_observations.csv", index=False)

    wf = walk_forward_k(obs)
    if wf:
        print(f"[walk-forward k] train {len(wf.train_dates)} phiên → k = {wf.k_train:.3f}; "
              f"test {len(wf.test_dates)} phiên: MAE hiệu chuẩn = {wf.mae_calibrated:.2f} bps, "
              f"MAE k=0.6 = {wf.mae_default:.2f} bps")
    rows = []
    for sym in symbols:
        t = schedule_value_test(storage, sym)
        if t.empty:
            continue
        t.to_csv(out_dir / f"schedule_test_{sym}.csv", index=False)
        summ = summarize_schedule_test(t); summ["symbol"] = sym; rows.append(summ)
    if rows:
        df = pd.DataFrame(rows).set_index("symbol")
        print("\n[Giá trị của chia lệnh — phiên test, |trượt giá| so với VWAP ngày, bps; mỗi phiên mô phỏng cả mua và bán]")
        print(df.round(2).to_string())
        df.to_csv(out_dir / "schedule_value_summary.csv")
        better = int((df["scheduled_abs_mean_bps"] < df["lumped_abs_mean_bps"]).sum())
        full = df["scheduled_fill_mean"] >= 0.95
        print(f"\n[Tóm tắt rổ] chia lệnh tốt hơn dồn lệnh ở {better}/{len(df)} mã; "
              f"median |trượt giá|: chia lệnh {df['scheduled_abs_mean_bps'].median():.1f} bps "
              f"vs dồn lệnh {df['lumped_abs_mean_bps'].median():.1f} bps.")
        print(f"  Mã khớp đủ ≥95% theo lịch ({int(full.sum())} mã): chia lệnh "
              f"{df.loc[full, 'scheduled_abs_mean_bps'].median():.1f} vs dồn lệnh "
              f"{df.loc[full, 'lumped_abs_mean_bps'].median():.1f} bps.")
        thin = df.index[~full].tolist()
        if thin:
            print(f"  Khớp không đủ (lệnh quá lớn so với thanh khoản, cần kéo dài thời gian/giảm khối lượng): "
                  f"{', '.join(thin)}")
        adj = df.index[df["adj_days"] > 0].tolist()
        if adj:
            print(f"  Có ngày nến lệch VWAP chính thức >1% (thường do điều chỉnh giá cổ tức/quyền): {', '.join(adj)}")
    print(f"\nĐã lưu bằng chứng vào {out_dir}")


if __name__ == "__main__":
    main()
