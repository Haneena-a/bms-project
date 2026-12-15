"""
build_baseline.py  (M7 - Manar)
1) Reads clean baseline data and outputs artifacts/baseline.json
2) Automatically validates the result (clean Week 3 + F4 dataset if available)
Location: inside grafana/ (next to 03_natural_baseline)
Run:      python build_baseline.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

# ------------------------------------------------------------------
# 1) Configuration (edit here only if parameters change)
# ------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "03_natural_baseline" / "data_normal_42d_RC_precision.csv"
OUT_PATH = HERE / "artifacts" / "baseline.json"

ZONES = ["Z1", "Z2", "Z3"]
TRAIN_DAYS = 14                 # Weeks 1-2 only
SAMPLE_SEC = 300                # One sample every 5 minutes
RATED_HVAC_W = {"Z1": 15000, "Z2": 25000, "Z3": 5000}   # From building_config.yaml
STAT_COLS = ["temperature", "outdoor_temperature", "person_count",
             "light_power_w", "hvac_power_w", "hvac_cooling_power_kw"]
ON_FRACTION = 0.01              # HVAC considered "actually ON" if power > 1% of rated capacity (5% left too few samples in Z1)


# ------------------------------------------------------------------
# 2) Helper functions
# ------------------------------------------------------------------
def mad_sigma(x):
    """Robust standard deviation: 1.4826 * MAD. Unaffected by outliers."""
    x = np.asarray(x, dtype=float)
    if len(x) == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def num(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


# ------------------------------------------------------------------
# 3) Load data and slice the first two weeks
# ------------------------------------------------------------------
if not CSV_PATH.exists():
    raise SystemExit(f"File not found: {CSV_PATH}\nMake sure 03_natural_baseline is placed next to this script.")

df = pd.read_csv(CSV_PATH)
t0 = df["sim_time"].min()
train = df[df["sim_time"] < t0 + TRAIN_DAYS * 86400].copy()

expected = TRAIN_DAYS * 86400 // SAMPLE_SEC
print(f"Total rows: {len(df)}")
print(f"Training rows (first {TRAIN_DAYS} days): {len(train)}  (expected {expected * len(ZONES)})")

# ------------------------------------------------------------------
# 4) Compute baseline metrics per zone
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
        print(f"Warning: {z} has {len(d)} samples instead of {expected}")

    # --- a) HVAC regression (plan equation): P = a + b*T_out + c*occ ---
    X = np.column_stack([np.ones(len(d)), d["outdoor_temperature"], d["person_count"]])
    y = d["hvac_power_w"].to_numpy(dtype=float)
    (a, b, c), *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ np.array([a, b, c])
    r2 = 1 - resid.var() / y.var() if y.var() > 0 else float("nan")

    # --- b) Effective COP (best suited for F4 detection): only when HVAC is ON ---
    on = d[d["hvac_power_w"] > ON_FRACTION * RATED_HVAC_W[z]]
    cop = on["hvac_cooling_power_kw"] * 1000.0 / on["hvac_power_w"]

    # --- c) Lighting ---
    lights_on = d[d["light_feedback"] == "ON"]
    lights_off = d[d["light_feedback"] == "OFF"]

    # --- d) Temperature and occupancy ---
    occupied = d["occupancy"] == "OCCUPIED"

    baseline[z] = {
        "hvac_regression": {
            "a": float(a), "b_T_out": float(b), "c_occ": float(c),
            "resid_median": float(np.median(resid)),
            "resid_sigma": mad_sigma(resid),
            "r2": num(r2),
            "note": "R2 is low because HVAC operates in on/off mode. Use cop for F4 detection.",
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

    # --- e) Descriptive statistics: mean, std, median, MAD, min, max, range ---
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
# 5) Write output file + summary
# ------------------------------------------------------------------
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
with open(OUT_PATH, "w", encoding="utf-8") as f:
    json.dump(baseline, f, indent=2, ensure_ascii=False)

print(f"\nDone. Written to: {OUT_PATH}\n")
print(f"{'Zone':<6}{'COP_Med':>10}{'COP_sig':>10}{'R2_Reg':>12}{'Light_ON(W)':>14}")
for z in ZONES:
    h = baseline[z]["hvac"]; r = baseline[z]["hvac_regression"]; l = baseline[z]["lighting"]
    print(f"{z:<6}{h['cop_median']:>10.3f}{h['cop_sigma']:>10.4f}{r['r2']:>12.3f}{l['on_power_w_median']:>14.1f}")


print("\n--- Descriptive Statistics (First 14 Days) ---")
print(f"{'zone':<5}{'column':<24}{'mean':>10}{'std':>10}{'median':>10}{'min':>10}{'max':>10}{'range':>10}")
for z in ZONES:
    for col_name, st in baseline[z]["stats"].items():
        print(f"{z:<5}{col_name:<24}{st['mean']:>10.2f}{st['std']:>10.2f}{st['median']:>10.2f}"
              f"{st['min']:>10.2f}{st['max']:>10.2f}{st['range']:>10.2f}")

# ------------------------------------------------------------------
# 6) Automated result verification
# ------------------------------------------------------------------
print("\n--- Result Verification ---")
ok_all = True

def check(cond, text):
    global ok_all
    print(("[OK]   " if cond else "[FAIL] ") + text)
    ok_all = ok_all and bool(cond)

def cop_of(d, z):
    on_ = d[d["hvac_power_w"] > ON_FRACTION * RATED_HVAC_W[z]]
    return on_["hvac_cooling_power_kw"] * 1000.0 / on_["hvac_power_w"]

# a) Core metrics
for z in ZONES:
    h = baseline[z]["hvac"]
    check(abs(h["cop_median"] - 3.0) < 0.01, f"{z}: Median COP = {h['cop_median']:.3f} (expected 3.0)")
    check(h["on_samples_used_for_cop"] > 100, f"{z}: COP sample count = {h['on_samples_used_for_cop']} (must be > 100)")

# b) Clean Week 3: no false alarms should trigger
wk3 = df[(df["sim_time"] >= t0 + 14 * 86400) & (df["sim_time"] < t0 + 21 * 86400)]
for z in ZONES:
    thr = baseline[z]["hvac"]["cop_median"] - 0.1      # Simple test threshold
    bad = int((cop_of(wk3[wk3["room_id"] == z], z) < thr).sum())
    check(bad == 0, f"{z}: COP samples below {thr:.2f} in clean Week 3 = {bad} (must be 0)")

# c) F4 dataset (optional): fault should be detected in at least one zone
F4_PATH = HERE / "04_v1_fault_datasets" / "data_v1_f4.csv"
if F4_PATH.exists():
    f4 = pd.read_csv(F4_PATH)
    total = 0
    for z in ZONES:
        thr = baseline[z]["hvac"]["cop_median"] - 0.1
        c = cop_of(f4[f4["room_id"] == z], z)
        total += int((c < thr).sum())
        print(f"       F4 {z}: samples below {thr:.2f} = {int((c < thr).sum())}  (min COP = {c.min():.2f})")
    check(total > 0, "F4: System detected the fault in at least one zone")
else:
    print("       (data_v1_f4.csv not found, skipped F4 check. Normal)")

print("\n" + ("All checks passed!" if ok_all else "One or more checks failed; review terminal output above."))