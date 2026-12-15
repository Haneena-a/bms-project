"""
sensitivity_more.py  (M12 - Manar)
Sensitivity analysis for faults F1, F2, F3, and F6 (including enhanced F6+) (F4 is in sensitivity_f4.py).
For each fault: varies one threshold parameter, and computes episode-level Precision and Recall
along with detection delay.

Required files in this folder (next to this script):
  03_natural_baseline/data_normal_42d_RC_precision.csv   (clean data to check false alarms)
  04_v1_fault_datasets/data_v1_f1.csv  f2  f3  f6
  05_v1_ground_truth/ground_truth_v1_f1.csv  f2  f3  f6
Optional:
  06_demand_response_scenarios/data_v1_d2.csv  data_v1_d3.csv

Run:     python sensitivity_more.py
Output:  artifacts/sensitivity_more.csv  and  artifacts/sensitivity_more.png
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent
NORMAL = HERE / "03_natural_baseline" / "data_normal_42d_RC_precision.csv"
D_FILES = [HERE / "06_demand_response_scenarios" / "data_v1_d2.csv",
           HERE / "06_demand_response_scenarios" / "data_v1_d3.csv"]
OUT_CSV = HERE / "artifacts" / "sensitivity_more.csv"
OUT_PNG = HERE / "artifacts" / "sensitivity_more.png"

RATED_LIGHT_W = {"Z1": 4000, "Z2": 6000, "Z3": 1500}
RATED_HVAC_W = {"Z1": 15000, "Z2": 25000, "Z3": 5000}
SUSTAIN = 3            # 3 consecutive anomalous samples (15 minutes) before triggering alarm, per plan state machine
STEP_MIN = 5


# ------------------------------------------------------------------ Data Loading
def load(path, gt_path=None):
    d = pd.read_csv(path)
    d["t"] = pd.to_datetime(d["timestamp"], utc=True)
    d["local"] = pd.to_datetime(d["local_timestamp"].str[:19])
    d = d.sort_values(["room_id", "t"]).reset_index(drop=True)
    events = []
    if gt_path is not None:
        g = pd.read_csv(gt_path)
        for _, e in g.iterrows():
            events.append((e["room_id"], pd.to_datetime(e["start_time"]), pd.to_datetime(e["end_time"])))
    return d, events


def after_hours(d):
    """After working hours + 30-minute grace period. Work hours: Sunday-Thursday, 08:00-16:00 local time."""
    wd = d["local"].dt.weekday                 # Monday=0 ... Sunday=6
    m = d["local"].dt.hour * 60 + d["local"].dt.minute
    workday = wd.isin([6, 0, 1, 2, 3])
    return ~(workday & (m >= 8 * 60) & (m < 16 * 60 + 30))


def run_length(mask, zone):
    """Length of consecutive True runs within each zone."""
    out = pd.Series(0, index=mask.index)
    for z in zone.unique():
        idx = zone.index[zone == z]
        m = mask.loc[idx]
        grp = (m != m.shift()).cumsum()
        out.loc[idx] = m.groupby(grp).cumcount().add(1).where(m, 0)
    return out


# ------------------------------------------------------------------ Detection Rules
def rule_f1(d, thr):                 # Lighting ON after hours while unoccupied
    anomaly = ((d["light_power_w"] >= thr * d["room_id"].map(RATED_LIGHT_W))
               & (d["occupancy"] == "UNOCCUPIED") & after_hours(d))
    return anomaly, SUSTAIN


def rule_f2(d, n):                   # Stuck lighting: command is OFF while feedback is ON
    anomaly = (d["light_command"] == "OFF") & (d["light_feedback"] == "ON") & (d["occupancy"] == "UNOCCUPIED")
    return anomaly, int(n)


def rule_f3(d, thr):                 # HVAC running while unoccupied outside precooling
    anomaly = ((d["hvac_power_w"] >= thr * d["room_id"].map(RATED_HVAC_W))
               & (d["occupancy"] == "UNOCCUPIED") & (d["precooling_active"] == 0))
    return anomaly, SUSTAIN


def rule_f6(d, n):                   # n consecutive identical temperature readings
    v = d["temperature"].round(3)
    same_as_prev = (v == v.groupby(d["room_id"]).shift())
    # Sample k in an identical run has k-1 prior matches
    run = run_length(same_as_prev, d["room_id"]) + 1
    run[~same_as_prev] = 1
    return run >= int(n), 1


def rule_f6_guard(d, n):             # Same as F6 + ignore steady readings near setpoint (temperature stabilizes naturally there)
    base, _ = rule_f6(d, n)
    return base & ((d["temperature"] - d["temperature_setpoint"]).abs() > 0.3), 1


RULES = {
    "F1": dict(fn=rule_f1, name="F1: light power threshold (fraction of rated)",
               values=[0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0, 1.1], fmt="{:.2f}"),
    "F2": dict(fn=rule_f2, name="F2: consecutive samples before alarm",
               values=[1, 2, 3, 4, 6, 8, 12, 24, 40], fmt="{:.0f}"),
    "F3": dict(fn=rule_f3, name="F3: HVAC power threshold (fraction of rated)",
               values=[0.05, 0.1, 0.15, 0.2, 0.21, 0.22, 0.25, 0.3, 0.4], fmt="{:.2f}"),
    "F6": dict(fn=rule_f6, name="F6: identical temperature readings in a row",
               values=[2, 3, 4, 5, 6, 8, 10, 12, 13], fmt="{:.0f}", file="f6"),
    "F6+": dict(fn=rule_f6_guard, name="F6 + setpoint guard: identical readings in a row",
                values=[2, 3, 4, 5, 6, 8, 10, 12, 13], fmt="{:.0f}", file="f6"),
}


# ------------------------------------------------------------------ Episodes (Alarms)
def episodes(d, anomaly, sustain):
    """Each contiguous block of samples after sustain condition is met = one alarm episode. Returns (zone, start, end)."""
    run = run_length(anomaly, d["room_id"])
    alarm = run >= sustain
    eps = []
    for z in d["room_id"].unique():
        sub = d[d["room_id"] == z]
        a = alarm.loc[sub.index]
        grp = (a != a.shift()).cumsum()
        for _, block in sub[a].groupby(grp[a]):
            eps.append((z, block["t"].iloc[0], block["t"].iloc[-1]))
    return eps


def evaluate(datasets, rule_fn, value):
    tp = fp = n_events = detected = 0
    delays = []
    for d, events in datasets:
        anomaly, sustain = rule_fn(d, value)
        eps = episodes(d, anomaly, sustain)
        used = set()
        for ei, (z, s, e) in enumerate(eps):
            hit = [k for k, (ez, es, ee) in enumerate(events) if ez == z and s < ee and e >= es]
            if hit:
                tp += 1
                used.update(hit)
            else:
                fp += 1
        n_events += len(events)
        for k in used:
            ez, es, ee = events[k]
            first = min(s for (z, s, e) in eps if z == ez and s < ee and e >= es)
            delays.append(max(0.0, (first - es).total_seconds() / 60))
        detected += len(used)
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = detected / n_events if n_events else float("nan")
    delay = float(np.mean(delays)) if delays else float("nan")
    return tp, fp, n_events, detected, precision, recall, delay


# ------------------------------------------------------------------ Execution
for p in (NORMAL,):
    if not p.exists():
        raise SystemExit(f"File not found: {p}")

clean = [(load(NORMAL)[0], [])]
for p in D_FILES:
    if p.exists():
        clean.append((load(p)[0], []))
        print(f"Loaded {p.name}")
    else:
        print(f"(Skipped {p.name}: not found)")

rows = []
for ft, cfg in RULES.items():
    fkey = cfg.get("file", ft.lower())
    data_p = HERE / "04_v1_fault_datasets" / f"data_v1_{fkey}.csv"
    gt_p = HERE / "05_v1_ground_truth" / f"ground_truth_v1_{fkey}.csv"
    if not data_p.exists() or not gt_p.exists():
        print(f"{ft}: missing files, skipped")
        continue
    faulty = load(data_p, gt_p)
    datasets = [faulty] + clean
    print(f"\n=== {cfg['name']} ===")
    print(f"{'value':>8}{'TP':>5}{'FP':>6}{'events':>8}{'found':>7}{'precision':>11}{'recall':>8}{'delay_min':>11}")
    for v in cfg["values"]:
        tp, fp, ne, det, pr, rc, dl = evaluate(datasets, cfg["fn"], v)
        rows.append(dict(fault=ft, value=v, TP=tp, FP=fp, events=ne, found=det,
                         precision=pr, recall=rc, delay_min=dl))
        print(f"{cfg['fmt'].format(v):>8}{tp:>5}{fp:>6}{ne:>8}{det:>7}{pr:>11.3f}{rc:>8.3f}{dl:>11.1f}")
    good = [r for r in rows if r["fault"] == ft and r["precision"] == 1.0 and r["recall"] == 1.0]
    if good:
        print(f"-> Precision=1 and Recall=1 from {min(r['value'] for r in good)} to {max(r['value'] for r in good)}")
    else:
        print("-> No threshold value achieves both Precision=1 and Recall=1 simultaneously")

res = pd.DataFrame(rows)
OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
res.to_csv(OUT_CSV, index=False)
print(f"\nTable saved: {OUT_CSV}")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 3, figsize=(14, 7))
    for ax, (ft, cfg) in zip(axes.ravel(), RULES.items()):
        r = res[res["fault"] == ft]
        if r.empty:
            continue
        ax.plot(r["value"], r["precision"], "o-", label="Precision")
        ax.plot(r["value"], r["recall"], "s--", label="Recall")
        ax.set_ylim(-0.05, 1.05)
        ax.set_title(cfg["name"], fontsize=9)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    axes.ravel()[-1].axis("off")
    fig.tight_layout()
    fig.savefig(OUT_PNG, dpi=150)
    print(f"Plot saved: {OUT_PNG}")
except ImportError:
    print("matplotlib not installed: pip install matplotlib")