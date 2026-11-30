"""Hiệu chuẩn & kiểm chứng; in kết quả + lưu CSV bằng chứng vào report/evidence/:
1. Spread ước lượng (từ nến) so với spread thật (sổ lệnh) → sai số, bù hiệu chỉnh cộng (app tự dùng)
   và kiểm định ngoài mẫu theo ngày của spread sau hiệu chỉnh
2. Hệ số k của luật căn bậc hai + walk-forward ngoài mẫu
3. Mô phỏng chia lệnh: rải theo lịch VWAP vs dồn lệnh — độ bám VWAP ngày (tracking error) và tỷ lệ khớp.
   Đây là mô phỏng trên giá VWAP từng khung, KHÔNG có phản ứng giá do chính lệnh → không phải số tiền tiết kiệm.

Chỉ dùng các mã trong rổ đã chốt (data_sample/universe.json) để bằng chứng khớp đúng rổ trong báo cáo.

Chạy: python scripts/calibrate.py          (sau khi đã có dữ liệu trong storage/market.db)
      python scripts/calibrate.py --full   (tính lại spread theo ngày cho MỌI phiên, mất khoảng 15 phút)
Mặc định chỉ tính bù các phiên chưa có trong bảng spread_daily (run_daily.py đã tính sau mỗi phiên).
"""
import argparse

import _bootstrap  # noqa: F401
from _bootstrap import ROOT

import pandas as pd

from analytics.calibration import calibrate
from analytics.evaluation import schedule_value_test, summarize_schedule_test, walk_forward_k
from analytics.spread_model import (_liquidity_values, accuracy_table, fit_calibration, in_universe, load_boards,
                                    out_of_sample_spread, paired_observations, refresh_spread_daily_if_stale,
                                    update_spread_daily)
from data.storage import Storage
from ssi_api.config import SPREAD_CAL_PATH, get_settings


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--full", action="store_true", help="tính lại spread theo ngày cho mọi phiên")
    args = ap.parse_args()
    settings = get_settings()
    storage = Storage(settings.db_path)
    all_syms = storage.symbols()
    symbols = in_universe(all_syms, settings.universe_path)
    extra = sorted(set(all_syms) - set(symbols))
    print(f"[rổ] {len(symbols)} mã trong universe.json" + (f"; bỏ {len(extra)} mã ngoài rổ: {', '.join(extra)}" if extra else ""))
    out_dir = ROOT / "report" / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 200)

    # 1. Spread
    boards = load_boards(settings.universe_path)
    if args.full:
        update_spread_daily(storage, symbols, boards)
    else:
        n = refresh_spread_daily_if_stale(storage, symbols, boards)
        print(f"[spread] spread_daily {'đã cập nhật ' + str(n) + ' dòng' if n else 'đã mới, không cần tính lại'}")
    pairs = paired_observations(storage)
    pairs = pairs[pairs["symbol"].isin(symbols)] if not pairs.empty else pairs
    liq = _liquidity_values(storage, symbols)
    cal = fit_calibration(storage, symbols, pairs, liq=liq)
    SPREAD_CAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    SPREAD_CAL_PATH.write_text(cal.to_json(), encoding="utf-8")
    (out_dir / "spread_calibration.json").write_text(cal.to_json(), encoding="utf-8")
    if pairs.empty:
        print("[spread] Chưa có phiên nào đủ sổ lệnh thật để kiểm chứng — app dùng ước lượng thô.")
    else:
        acc = accuracy_table(pairs)
        pairs.to_csv(out_dir / "spread_pairs.csv", index=False)
        acc.to_csv(out_dir / "spread_accuracy.csv", index=False)
        print(f"[spread] {len(pairs)} cặp (mã×ngày), {pairs['symbol'].nunique()} mã, "
              f"{pairs['trading_date'].nunique()} phiên có cả spread thật và ước lượng (trong mẫu, chưa hiệu chỉnh):")
        print(acc.round(2).to_string(index=False))
        print(f"[spread] bù cộng thật − ước lượng (bps): { {k: round(v, 2) for k, v in cal.offsets.items()} }")
        oos = out_of_sample_spread(pairs, liq)
        if not oos.empty:
            oos.to_csv(out_dir / "spread_oos.csv", index=False)
            print("[spread] Kiểm định NGOÀI MẪU (mỗi ngày chỉ fit bằng các ngày trước nó):")
            print(oos.round(2).to_string(index=False))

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
        print("\n[Mô phỏng chia lệnh — phiên test, |độ lệch| giá khớp so với VWAP ngày (tracking error), bps; "
              "mỗi phiên mô phỏng cả mua và bán. Không mô hình hóa tác động giá của chính lệnh.]")
        print(df.round(2).to_string())
        df.to_csv(out_dir / "schedule_value_summary.csv")
        better = int((df["scheduled_abs_mean_bps"] < df["lumped_abs_mean_bps"]).sum())
        full = df["scheduled_fill_mean"] >= 0.95
        print(f"\n[Tóm tắt rổ] lịch rải bám VWAP ngày sát hơn dồn lệnh ở {better}/{len(df)} mã; "
              f"median |độ lệch so với VWAP|: rải {df['scheduled_abs_mean_bps'].median():.1f} bps "
              f"vs dồn {df['lumped_abs_mean_bps'].median():.1f} bps (không phải chi phí tiết kiệm được).")
        print(f"  Tỷ lệ khớp trung bình: rải {df['scheduled_fill_mean'].mean():.1%} vs dồn "
              f"{df['lumped_fill_mean'].mean():.1%} (trần tham gia 25% KL mỗi khung).")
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
