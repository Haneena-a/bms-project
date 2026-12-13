#!/usr/bin/env python3
"""Load the BMS handover CSVs into InfluxDB v2 following the shared contract.

Measurements: power(kw), energy(kwh_total), env(temp_in, temp_out, occ).
Tags: zone, load.  (alarm is written live by Node-RED, not from the CSVs.)

Usage:
    python scripts/load_to_influx.py --dry-run          # parse only, no writes
    python scripts/load_to_influx.py baseline           # one dataset
    python scripts/load_to_influx.py f1 f2 d2           # several datasets
    python scripts/load_to_influx.py all                # everything

Environment variables:
    INFLUX_TOKEN   (required for real writes; never hardcode it)
    INFLUX_URL     (default http://localhost:8086)
    INFLUX_ORG     (default bms)
    BMS_DATA_DIR   (default ~/bms/handover_M2_M11_20261212)
"""
import os
import sys

from pathlib import Path
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]

def resolve_csv(rel):
    fp = Path(BASE) / rel
    if fp.exists():
        return str(fp)
    fname = Path(rel).name
    for d in (REPO_ROOT / 'artifacts', REPO_ROOT):
        if d.exists():
            m = list(d.rglob(fname))
            if m:
                return str(m[0])
    raise SystemExit(f'CSV not found: {fname}')


BASE = os.path.expanduser(os.environ.get("BMS_DATA_DIR", "~/bms/handover_M2_M11_20261212"))
URL = os.environ.get("INFLUX_URL", "http://localhost:8086")
ORG = os.environ.get("INFLUX_ORG", "bms")

# dataset name -> (csv path inside the handover package, target bucket)
DATASETS = {
    "baseline": ("03_natural_baseline/data_normal_42d_RC_precision.csv", "bms_baseline"),
    "f1": ("04_v1_fault_datasets/data_v1_f1.csv", "bms_v1_f1"),
    "f2": ("04_v1_fault_datasets/data_v1_f2.csv", "bms_v1_f2"),
    "f3": ("04_v1_fault_datasets/data_v1_f3.csv", "bms_v1_f3"),
    "f4": ("04_v1_fault_datasets/data_v1_f4.csv", "bms_v1_f4"),
    "f5": ("04_v1_fault_datasets/data_v1_f5_corrected.csv", "bms_v1_f5"),
    "f6": ("04_v1_fault_datasets/data_v1_f6.csv", "bms_v1_f6"),
    "d2": ("06_demand_response_scenarios/data_v1_d2.csv", "bms_v1_d2"),
    "d3": ("06_demand_response_scenarios/data_v1_d3.csv", "bms_v1_d3"),
    "v2": ("07_v2_blind_test/data_v2.csv", "bms_v2"),  # blind test: do NOT use for tuning
}

# The contract allows only these two load values (no "total").
LOADS = ["light", "hvac"]


def build_frames(path):
    """Convert one handover CSV into the contract's three measurements."""
    d = pd.read_csv(path)
    d["time"] = pd.to_datetime(d["timestamp"], utc=True)
    d["zone"] = d["room_id"]
    if d.duplicated(["time", "zone"]).any():
        raise SystemExit(f"duplicate (time, zone) rows in {path}")

    power, energy = [], []
    for ld in LOADS:
        p = d[["time", "zone"]].copy()
        p["load"] = ld
        p["kw"] = d[f"{ld}_power_w"].astype(float) / 1000.0
        power.append(p)

        e = d[["time", "zone"]].copy()
        e["load"] = ld
        e["kwh_total"] = d[f"{ld}_energy_kwh"].astype(float)  # cumulative counter
        energy.append(e)

    env = d[["time", "zone"]].copy()
    env["temp_in"] = d["temperature"].astype(float)
    env["temp_out"] = d["outdoor_temperature"].astype(float)
    env["occ"] = d["person_count"].astype(int)  # number of people in the zone

    frames = {"power": pd.concat(power), "energy": pd.concat(energy), "env": env}
    return {k: v.set_index("time") for k, v in frames.items()}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    names = list(DATASETS) if (not args or args == ["all"]) else args

    unknown = [n for n in names if n not in DATASETS]
    if unknown:
        raise SystemExit(f"unknown dataset(s): {unknown}. Choose from: {list(DATASETS)} or 'all'")

    if not dry:
        token = os.environ.get("INFLUX_TOKEN")
        if not token:
            raise SystemExit("INFLUX_TOKEN is not set. Run: export INFLUX_TOKEN='...'")
        from influxdb_client import InfluxDBClient
        from influxdb_client.client.write_api import SYNCHRONOUS

        client = InfluxDBClient(url=URL, token=token, org=ORG, timeout=120000)
        wapi = client.write_api(write_options=SYNCHRONOUS)

    for n in names:
        rel, bucket = DATASETS[n]
        frames = build_frames(resolve_csv(rel))
        for meas, df in frames.items():
            tags = ["zone", "load"] if "load" in df.columns else ["zone"]
            if dry:
                print(f"[dry] {n:8s} -> {bucket:13s} {meas:6s} rows={len(df)}")
                continue
            for i in range(0, len(df), 20000):
                wapi.write(
                    bucket=bucket,
                    org=ORG,
                    record=df.iloc[i : i + 20000],
                    data_frame_measurement_name=meas,
                    data_frame_tag_columns=tags,
                )
        if not dry:
            print(f"done {n} -> {bucket}")

    if not dry:
        client.close()


if __name__ == "__main__":
    main()
