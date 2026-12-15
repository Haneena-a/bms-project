"""
build_baseline.py  (م7 - منار)
1) يقرأ البيانات النظيفة ويطلع artifacts/baseline.json
2) وبعدها يفحص النتيجة لحاله (أسبوع 3 النظيف + ملف F4 إذا موجود)
مكان الملف: جوّا مجلد BMS_MANAR (جنب مجلد 03_natural_baseline)
التشغيل:   python build_baseline.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")   # عشان العربي يطلع صح بالتيرمنال

# ------------------------------------------------------------------
# 1) الإعدادات (غيّري هون بس إذا تغيّر شي)
# ------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "03_natural_baseline" / "data_normal_42d_RC_precision.csv"
OUT_PATH = HERE / "artifacts" / "baseline.json"

ZONES = ["Z1", "Z2", "Z3"]
TRAIN_DAYS = 14                 # الأسبوعين 1-2 فقط
SAMPLE_SEC = 300                # عينة كل 5 دقايق
RATED_HVAC_W = {"Z1": 15000, "Z2": 25000, "Z3": 5000}   # من building_config.yaml
STAT_COLS = ["temperature", "outdoor_temperature", "person_count",
            "light_power_w", "hvac_power_w", "hvac_cooling_power_kw"]
ON_FRACTION = 0.01              # التكييف "شغال فعلاً" إذا استهلاكه > 1% من قدرته (5% كان يترك عينات قليلة بـ Z1)


# ------------------------------------------------------------------
# 2) دوال مساعدة
# ------------------------------------------------------------------
def mad_sigma(x):
    """انحراف معياري قوي: 1.4826 × MAD. ما بيتأثر بالقيم الشاذة."""
    x = np.asarray(x, dtype=float)
    if len(x) == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def num(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


# ------------------------------------------------------------------
# 3) قراءة البيانات وقص أول أسبوعين
# ------------------------------------------------------------------
if not CSV_PATH.exists():
    raise SystemExit(f"ما لقيت الملف: {CSV_PATH}\nتأكدي إن مجلد 03_natural_baseline جنب هالسكربت.")

df = pd.read_csv(CSV_PATH)
t0 = df["sim_time"].min()
train = df[df["sim_time"] < t0 + TRAIN_DAYS * 86400].copy()

expected = TRAIN_DAYS * 86400 // SAMPLE_SEC
print(f"عدد الصفوف الكلي: {len(df)}")
print(f"صفوف التدريب (أول {TRAIN_DAYS} يوم): {len(train)}  (المتوقع {expected * len(ZONES)})")

# ------------------------------------------------------------------
# 4) حساب الـ baseline لكل منطقة
# ------------------------------------------------------------------
baseline = {
    "meta": {
        "source_file": CSV_PATH.name,
        "train_days": TRAIN_DAYS,
        "sample_seconds": SAMPLE_SEC,
        "train_start_sim_time": int(t0),
        "train_end_sim_time": int(t0 + TRAIN_DAYS * 86400),
    }
}

for z in ZONES:
    d = train[train["room_id"] == z]
    if len(d) != expected:
        print(f"تنبيه: {z} فيها {len(d)} عينة بدل {expected}")

    # --- أ) انحدار التكييف (معادلة الخطة): P = a + b*T_out + c*occ ---
    X = np.column_stack([np.ones(len(d)), d["outdoor_temperature"], d["person_count"]])
    y = d["hvac_power_w"].to_numpy(dtype=float)
    (a, b, c), *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ np.array([a, b, c])
    r2 = 1 - resid.var() / y.var() if y.var() > 0 else float("nan")

    # --- ب) COP الفعلي (أنسب لكشف F4): فقط لما التكييف شغال ---
    on = d[d["hvac_power_w"] > ON_FRACTION * RATED_HVAC_W[z]]
    cop = on["hvac_cooling_power_kw"] * 1000.0 / on["hvac_power_w"]

    # --- ج) الإنارة ---
    lights_on = d[d["light_feedback"] == "ON"]
    lights_off = d[d["light_feedback"] == "OFF"]

    # --- د) الحرارة والإشغال ---
    occupied = d["occupancy"] == "OCCUPIED"

    baseline[z] = {
        "hvac_regression": {
            "a": float(a), "b_T_out": float(b), "c_occ": float(c),
            "resid_median": float(np.median(resid)),
            "resid_sigma": mad_sigma(resid),
            "r2": num(r2),
            "note": "R2 منخفض لأن التكييف on/off. استخدمي cop للكشف عن F4.",
        },
        "hvac": {
            "p_max_w": float(y.max()),
            "on_fraction": float((y > 0).mean()),
            "on_samples_used_for_cop": int(len(on)),
            "cop_median": num(cop.median()),
            "cop_sigma": mad_sigma(cop),
            "cop_p01": num(cop.quantile(0.01)),
            "cop_p99": num(cop.quantile(0.99)),
        },
        "lighting": {
            "on_power_w_median": num(lights_on["light_power_w"].median()),
            "on_power_w_sigma": mad_sigma(lights_on["light_power_w"]),
            "off_power_w_max": num(lights_off["light_power_w"].max()),
            "on_fraction": float((d["light_feedback"] == "ON").mean()),
        },
        "temperature": {
            "median": num(d["temperature"].median()),
            "sigma": mad_sigma(d["temperature"]),
            "occupied_median": num(d.loc[occupied, "temperature"].median()),
            "unoccupied_median": num(d.loc[~occupied, "temperature"].median()),
        },
        "occupancy": {
            "occupied_fraction": float(occupied.mean()),
            "person_count_max": int(d["person_count"].max()),
        },
    }

    # --- هـ) إحصائيات وصفية: المتوسط، الانحراف المعياري، الوسيط، MAD، الحد الأدنى والأعلى، المدى ---
    baseline[z]["stats"] = {}
    for col_name in STAT_COLS:
        v = d[col_name].astype(float)
        baseline[z]["stats"][col_name] = {
            "mean": float(v.mean()),
            "std": float(v.std()),
            "median": float(v.median()),
            "mad_sigma": mad_sigma(v),
            "min": float(v.min()),
            "max": float(v.max()),
            "range": float(v.max() - v.min()),
        }

# ------------------------------------------------------------------
# 5) كتابة الملف + ملخص
# ------------------------------------------------------------------
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
with open(OUT_PATH, "w", encoding="utf-8") as f:
    json.dump(baseline, f, indent=2, ensure_ascii=False)

print(f"\nتم. انكتب: {OUT_PATH}\n")
print(f"{'منطقة':<6}{'COP وسيط':>10}{'COP σ':>10}{'R2 انحدار':>12}{'إنارة ON (W)':>14}")
for z in ZONES:
    h = baseline[z]["hvac"]; r = baseline[z]["hvac_regression"]; l = baseline[z]["lighting"]
    print(f"{z:<6}{h['cop_median']:>10.3f}{h['cop_sigma']:>10.4f}{r['r2']:>12.3f}{l['on_power_w_median']:>14.1f}")


print("\n--- إحصائيات وصفية (أول 14 يوم) ---")
print(f"{'zone':<5}{'column':<24}{'mean':>10}{'std':>10}{'median':>10}{'min':>10}{'max':>10}{'range':>10}")
for z in ZONES:
    for col_name, st in baseline[z]["stats"].items():
        print(f"{z:<5}{col_name:<24}{st['mean']:>10.2f}{st['std']:>10.2f}{st['median']:>10.2f}"
              f"{st['min']:>10.2f}{st['max']:>10.2f}{st['range']:>10.2f}")

# ------------------------------------------------------------------
# 6) فحص تلقائي للنتيجة
# ------------------------------------------------------------------
print("\n--- فحص النتيجة ---")
ok_all = True

def check(cond, text):
    global ok_all
    print(("[OK]   " if cond else "[فشل] ") + text)
    ok_all = ok_all and bool(cond)

def cop_of(d, z):
    on_ = d[d["hvac_power_w"] > ON_FRACTION * RATED_HVAC_W[z]]
    return on_["hvac_cooling_power_kw"] * 1000.0 / on_["hvac_power_w"]

# أ) الأرقام نفسها
for z in ZONES:
    h = baseline[z]["hvac"]
    check(abs(h["cop_median"] - 3.0) < 0.01, f"{z}: COP الوسيط = {h['cop_median']:.3f} (المتوقع 3.0)")
    check(h["on_samples_used_for_cop"] > 100, f"{z}: عدد عينات COP = {h['on_samples_used_for_cop']} (لازم > 100)")

# ب) الأسبوع 3 النظيف: ما لازم يطلع أي إنذار
wk3 = df[(df["sim_time"] >= t0 + 14 * 86400) & (df["sim_time"] < t0 + 21 * 86400)]
for z in ZONES:
    thr = baseline[z]["hvac"]["cop_median"] - 0.1      # عتبة تجريبية بسيطة
    bad = int((cop_of(wk3[wk3["room_id"] == z], z) < thr).sum())
    check(bad == 0, f"{z}: عينات COP تحت {thr:.2f} بالأسبوع 3 النظيف = {bad} (لازم 0)")

# ج) ملف F4 (اختياري): لازم يطلع شي بمنطقة وحدة على الأقل
F4_PATH = HERE / "04_v1_fault_datasets" / "data_v1_f4.csv"
if F4_PATH.exists():
    f4 = pd.read_csv(F4_PATH)
    total = 0
    for z in ZONES:
        thr = baseline[z]["hvac"]["cop_median"] - 0.1
        c = cop_of(f4[f4["room_id"] == z], z)
        total += int((c < thr).sum())
        print(f"       F4 {z}: عينات تحت {thr:.2f} = {int((c < thr).sum())}  (أدنى COP = {c.min():.2f})")
    check(total > 0, "F4: النظام لقى العطل بمنطقة وحدة على الأقل")
else:
    print("       (ملف data_v1_f4.csv مو موجود، تخطّيت فحص F4. عادي)")

print("\n" + ("كل الفحوصات نجحت" if ok_all else "في فحص فشل، ابعتيلي كل اللي طلع بالتيرمنال"))
