"""
sensitivity_f4.py  (م12 - منار)
تحليل الحساسية لعطل F4 (هبوط COP):
نجرّب عتبات COP مختلفة ونحسب Precision و Recall لكل عتبة، ونرسم المنحنى.

المطلوب بالمجلد (جنب هالملف):
  04_v1_fault_datasets/data_v1_f4.csv
  05_v1_ground_truth/ground_truth_v1_f4.csv
  artifacts/baseline.json                      (من build_baseline.py)
اختياري (لفحص الإنذارات الكاذبة على أحداث D2 و D3):
  06_demand_response_scenarios/data_v1_d2.csv  و data_v1_d3.csv

التشغيل:  python sensitivity_f4.py
الناتج:   artifacts/sensitivity_f4.csv  و  artifacts/sensitivity_f4.png
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent
F4_CSV = HERE / "04_v1_fault_datasets" / "data_v1_f4.csv"
F4_GT = HERE / "05_v1_ground_truth" / "ground_truth_v1_f4.csv"
BASELINE = HERE / "artifacts" / "baseline.json"
EXTRA_CSVS = [HERE / "06_demand_response_scenarios" / "data_v1_d2.csv",
              HERE / "06_demand_response_scenarios" / "data_v1_d3.csv"]
OUT_CSV = HERE / "artifacts" / "sensitivity_f4.csv"
OUT_PNG = HERE / "artifacts" / "sensitivity_f4.png"

RATED_HVAC_W = {"Z1": 15000, "Z2": 25000, "Z3": 5000}
ON_FRACTION = 0.01          # نفس القيمة بـ build_baseline.py
MIN_HITS = 3                # لازم 3 عينات شاذة (تكييف شغال) ضمن العطل حتى نعتبره انكشف
THRESHOLDS = [round(x, 2) for x in np.arange(1.5, 3.31, 0.1)]   # عتبات COP للتجربة

for p in (F4_CSV, F4_GT, BASELINE):
    if not p.exists():
        raise SystemExit(f"ما لقيت الملف: {p}")

cop_nominal = json.load(open(BASELINE, encoding="utf-8"))["Z1"]["hvac"]["cop_median"]


def load(path):
    d = pd.read_csv(path)
    d["t"] = pd.to_datetime(d["timestamp"], utc=True)
    rated = d["room_id"].map(RATED_HVAC_W)
    d["on"] = d["hvac_power_w"] > ON_FRACTION * rated
    d["cop"] = np.where(d["on"], d["hvac_cooling_power_kw"] * 1000 / d["hvac_power_w"].replace(0, np.nan), np.nan)
    d["cop"] = d["cop"].round(3)
    return d


# --- بيانات F4 + الحقيقة المرجعية ---
f4 = load(F4_CSV)
gt = pd.read_csv(F4_GT)
f4["fault"] = False
for _, ev in gt.iterrows():
    s, e = pd.to_datetime(ev["start_time"]), pd.to_datetime(ev["end_time"])
    f4.loc[(f4["room_id"] == ev["room_id"]) & (f4["t"] >= s) & (f4["t"] < e), "fault"] = True

# --- أحداث طبيعية (ما لازم تطلع عليها إنذارات) ---
extras = []
for p in EXTRA_CSVS:
    if p.exists():
        x = load(p)
        x["fault"] = False
        extras.append(x)
        print(f"تم تحميل {p.name}")
    else:
        print(f"(تخطّيت {p.name}: مو موجود)")
all_data = pd.concat([f4] + extras, ignore_index=True)
on = all_data[all_data["on"]]

n_fault_on = int(on["fault"].sum())
print(f"\nCOP الطبيعي = {cop_nominal:.3f}")
print(f"عينات تكييف شغال داخل العطل: {n_fault_on} | خارجه: {int((~on['fault']).sum())}\n")

# --- تجربة العتبات ---
rows = []
for thr in THRESHOLDS:
    alarm = on["cop"] <= thr
    tp = int((alarm & on["fault"]).sum())
    fp = int((alarm & ~on["fault"]).sum())
    fn = int((~alarm & on["fault"]).sum())
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    detected = tp >= MIN_HITS                     # هل انكشف العطل كحدث؟
    rows.append({"cop_threshold": thr, "TP": tp, "FP": fp, "FN": fn,
                 "precision": precision, "recall": recall, "event_detected": detected})
res = pd.DataFrame(rows)

OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
res.to_csv(OUT_CSV, index=False)

print(f"{'thr':>5}{'TP':>6}{'FP':>7}{'FN':>6}{'precision':>11}{'recall':>9}  event")
for r in res.itertuples():
    print(f"{r.cop_threshold:>5.1f}{r.TP:>6}{r.FP:>7}{r.FN:>6}{r.precision:>11.3f}{r.recall:>9.3f}  {'نعم' if r.event_detected else 'لا'}")

# --- أفضل مجال للعتبة: Precision = 1 و Recall = 1 ---
good = res[(res["precision"] == 1.0) & (res["recall"] == 1.0)]
if len(good):
    lo, hi = good["cop_threshold"].min(), good["cop_threshold"].max()
    print(f"\nالعتبات اللي بتعطي Precision=1 و Recall=1: من {lo} إلى {hi}")
    print(f"اقتراح: خدي العتبة اللي بالنص تقريباً = {round((lo + hi) / 2, 1)} (بعيدة عن الحدّين، فآمنة)")
else:
    print("\nما في عتبة بتعطي Precision و Recall = 1 مع بعض. شوفي الجدول.")

# --- الرسم ---
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(res["cop_threshold"], res["precision"], "o-", label="Precision")
    ax.plot(res["cop_threshold"], res["recall"], "s--", label="Recall")
    ax.axvline(cop_nominal, color="gray", linestyle=":", label=f"COP normal = {cop_nominal:.1f}")
    ax.axvline(1.8, color="red", linestyle=":", label="COP with F4 fault = 1.8")
    ax.set_xlabel("COP threshold (alarm if COP <= threshold)")
    ax.set_ylabel("score")
    ax.set_ylim(-0.05, 1.05)
    ax.set_title("F4 sensitivity: precision / recall vs COP threshold")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT_PNG, dpi=150)
    print(f"\nانحفظ الرسم: {OUT_PNG}")
except ImportError:
    print("\nما في matplotlib، فما انرسم المنحنى. نزّليها بـ: pip install matplotlib")

print(f"انحفظ الجدول: {OUT_CSV}")
