"""Load BMS handover CSVs into InfluxDB v2 (power, energy, env). Tags: zone, load.
Usage: python load_to_influx.py baseline f1 ... v2 | all  [--dry-run]
Token comes from env var INFLUX_TOKEN (never hardcode it)."""
import os, sys
import pandas as pd

BASE = os.path.expanduser("~/bms/handover_M2_M11_20261212")
URL, ORG = "http://localhost:8086", "bms"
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
    "v2": ("07_v2_blind_test/data_v2.csv", "bms_v2"),
}
LOADS = ["light", "hvac", "total"]

def build_frames(path):
    d = pd.read_csv(path)
    d["time"] = pd.to_datetime(d["timestamp"], utc=True)
    d["zone"] = d["room_id"]
    if d.duplicated(["time", "zone"]).any():
        raise SystemExit(f"duplicate (time,zone) rows in {path}")
    power, energy = [], []
    for ld in LOADS:
        p = d[["time", "zone"]].copy(); p["load"] = ld
        p["kw"] = d[f"{ld}_power_w"].astype(float) / 1000.0
        power.append(p)
        e = d[["time", "zone"]].copy(); e["load"] = ld
        e["kwh_total"] = d[f"{ld}_energy_kwh"].astype(float)
        energy.append(e)
    env = d[["time", "zone"]].copy()
    env["temp_in"] = d["temperature"].astype(float)
    env["temp_out"] = d["outdoor_temperature"].astype(float)
    env["occ"] = (d["occupancy"].str.upper() == "OCCUPIED").astype(int)
    fr = {"power": pd.concat(power), "energy": pd.concat(energy), "env": env}
    return {k: v.set_index("time") for k, v in fr.items()}

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    names = list(DATASETS) if (not args or args == ["all"]) else args
    if not dry:
        from influxdb_client import InfluxDBClient
        from influxdb_client.client.write_api import SYNCHRONOUS
        client = InfluxDBClient(url=URL, token=os.environ["INFLUX_TOKEN"], org=ORG, timeout=120000)
        wapi = client.write_api(write_options=SYNCHRONOUS)
    for n in names:
        rel, bucket = DATASETS[n]
        frames = build_frames(os.path.join(BASE, rel))
        for meas, df in frames.items():
            tags = ["zone", "load"] if "load" in df.columns else ["zone"]
            if dry:
                print(f"[dry] {n:8s} -> {bucket:13s} {meas:6s} rows={len(df)}")
                continue
            for i in range(0, len(df), 20000):
                wapi.write(bucket=bucket, org=ORG, record=df.iloc[i:i+20000],
                           data_frame_measurement_name=meas, data_frame_tag_columns=tags)
        if not dry:
            print(f"done {n} -> {bucket}")
    if not dry:
        client.close()

if __name__ == "__main__":
    main()