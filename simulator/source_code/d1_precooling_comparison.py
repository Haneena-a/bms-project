import yaml
import pandas as pd

from pathlib import Path
from physics_model import RoomPhysics


BASE = Path("output/data_normal_42d_RC_precision.csv")
CONFIG = Path("building_config.yaml")

OUTPUT_ENABLED = Path("output/d1_precooling_enabled.csv")
OUTPUT_DISABLED = Path("output/d1_precooling_disabled.csv")
OUTPUT_REPORT = Path("output/d1_precooling_comparison_report.csv")

ZONE_IDS = ["Z1", "Z2", "Z3"]
START = pd.Timestamp("2026-01-04 07:10:00+03:00")
END = pd.Timestamp("2026-01-04 08:00:00+03:00")
STEP_SECONDS = 300


def validate_paths():
    required = [BASE, CONFIG]

    for path in required:
        if not path.is_file():
            raise FileNotFoundError(f"Required file missing: {path}")

    outputs = [OUTPUT_ENABLED, OUTPUT_DISABLED, OUTPUT_REPORT]

    existing = [str(path) for path in outputs if path.exists()]

    if existing:
        raise FileExistsError(
            "Refusing to overwrite existing outputs: "
            + ", ".join(existing)
        )


def load_inputs():
    with CONFIG.open("r") as file:
        config = yaml.safe_load(file)

    df = pd.read_csv(BASE)
    df["local_timestamp"] = pd.to_datetime(
        df["local_timestamp"], utc=True
    ).dt.tz_convert("Etc/GMT-3")

    df = df[
        (df["local_timestamp"] >= START)
        & (df["local_timestamp"] <= END)
        & (df["room_id"].isin(ZONE_IDS))
    ].copy()

    expected_times = pd.date_range(
        START, END, freq="5min"
    )

    for zone in ZONE_IDS:
        zone_df = df[df["room_id"] == zone]

        if len(zone_df) != len(expected_times):
            raise ValueError(
                f"{zone}: expected {len(expected_times)} records, "
                f"found {len(zone_df)}"
            )

        actual_times = list(zone_df["local_timestamp"])

        if actual_times != list(expected_times):
            raise ValueError(
                f"{zone}: timestamps are missing, duplicated, "
                "or out of order"
            )

    return config, df


def run_branch(config, source, precooling_enabled):
    rooms_config = {
        room["id"]: room for room in config["rooms"]
    }

    states = {}
    records = []

    initial = source[source["local_timestamp"] == START]

    for zone in ZONE_IDS:
        row = initial[initial["room_id"] == zone].iloc[0]

        physics = RoomPhysics(rooms_config[zone])

        physics.temperature = float(row["temperature"])

        states[zone] = {
            "physics": physics,
            "hvac_energy": float(row["hvac_energy_kwh"]),
            "light_energy": float(row["light_energy_kwh"]),
            "total_energy": float(row["total_energy_kwh"]),
        }

    future = source[source["local_timestamp"] > START]

    for _, row in future.iterrows():
        zone = row["room_id"]
        state = states[zone]
        physics = state["physics"]

        timestamp = row["local_timestamp"]
        is_precooling = timestamp < END

        schedule_enabled = (
            bool(row["hvac_schedule_enabled"])
            and (precooling_enabled or not is_precooling)
        )

        setpoint = float(row["temperature_setpoint"])

        if precooling_enabled:
            # Replay the exact controller output recorded by the
            # original simulation. This avoids control drift caused
            # by CSV temperature rounding.
            hvac_fraction = float(
                row["hvac_feedback_fraction"]
            )
        else:
            # Counterfactual branch: independently recompute HVAC
            # demand using the same original proportional controller.
            hvac_fraction = physics.calculate_hvac_fraction(
                setpoint=setpoint,
                modulation_band_c=2.0,
                enabled=schedule_enabled,
            )

        hvac_on = hvac_fraction > 0.0

        # Match the original simulation engine:
        # lighting heat is not passed to update_temperature.
        temperature = physics.update_temperature(
            outdoor_temperature=float(row["outdoor_temperature"]),
            occupancy=int(row["person_count"]),
            hvac_on=hvac_on,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=hvac_fraction,
        )

        light_on = row["light_feedback"] == "ON"

        total_power = physics.calculate_power(
            hvac_on=hvac_on,
            light_on=light_on,
            hvac_fraction=hvac_fraction,
        )

        hvac_power = physics.hvac_power
        light_power = physics.light_power
        cooling_kw = physics.last_cooling_w / 1000.0

        state["hvac_energy"] += (
            hvac_power * STEP_SECONDS / 3600000
        )
        state["light_energy"] += (
            light_power * STEP_SECONDS / 3600000
        )
        state["total_energy"] += (
            total_power * STEP_SECONDS / 3600000
        )

        records.append({
            "timestamp": timestamp.isoformat(),
            "room_id": zone,
            "branch": (
                "enabled" if precooling_enabled else "disabled"
            ),
            "precooling_active": int(
                is_precooling and precooling_enabled
            ),
            "hvac_schedule_enabled": int(schedule_enabled),
            "temperature": round(temperature, 3),
            "outdoor_temperature": float(row["outdoor_temperature"]),
            "person_count": int(row["person_count"]),
            "hvac_feedback": "ON" if hvac_on else "OFF",
            "hvac_feedback_fraction": hvac_fraction,
            "hvac_power_w": round(hvac_power, 2),
            "hvac_cooling_power_kw": round(cooling_kw, 3),
            "light_power_w": round(light_power, 2),
            "hvac_energy_kwh": round(state["hvac_energy"], 5),
            "light_energy_kwh": round(state["light_energy"], 5),
            "total_energy_kwh": round(state["total_energy"], 5),
        })

    return pd.DataFrame(records)



def validate_enabled_replay(enabled, source):
    """
    Verify that the enabled branch reproduces the original
    natural simulation within CSV rounding tolerances.
    """

    original = source[source["local_timestamp"] > START].copy()

    replay = enabled.copy()

    original["timestamp_utc"] = pd.to_datetime(
        original["local_timestamp"], utc=True
    )

    replay["timestamp_utc"] = pd.to_datetime(
        replay["timestamp"], utc=True
    )

    columns = [
        "temperature",
        "hvac_power_w",
        "hvac_cooling_power_kw",
        "light_power_w",
        "hvac_energy_kwh",
        "light_energy_kwh",
        "total_energy_kwh",
    ]

    original_columns = [
        "room_id", "timestamp_utc", "hvac_feedback", *columns
    ]

    replay_columns = [
        "room_id", "timestamp_utc", "hvac_feedback", *columns
    ]

    merged = replay[replay_columns].merge(
        original[original_columns],
        on=["room_id", "timestamp_utc"],
        how="outer",
        suffixes=("_replay", "_original"),
        indicator=True,
    )

    if len(merged) != len(replay):
        raise AssertionError(
            "Replay/original row count mismatch."
        )

    if not (merged["_merge"] == "both").all():
        raise AssertionError(
            "Replay timestamps do not match original timestamps."
        )

    state_mismatches = (
        merged["hvac_feedback_replay"]
        != merged["hvac_feedback_original"]
    ).sum()

    if state_mismatches:
        raise AssertionError(
            f"HVAC state mismatches: {state_mismatches}"
        )

    tolerances = {
        "temperature": 0.002,
        "hvac_power_w": 0.02,
        "hvac_cooling_power_kw": 0.0011,
        "light_power_w": 0.02,
        "hvac_energy_kwh": 0.00002,
        "light_energy_kwh": 0.00002,
        "total_energy_kwh": 0.00002,
    }

    print("\n========== D1 ENABLED REPLAY AUDIT ==========")
    print("Matched records:", len(merged))
    print("HVAC state mismatches:", state_mismatches)

    failures = []

    for column, tolerance in tolerances.items():
        error = (
            merged[f"{column}_replay"]
            - merged[f"{column}_original"]
        ).abs()

        maximum_error = float(error.max())

        passed = maximum_error <= tolerance

        print(
            f"{column}: max_error={maximum_error:.8f} "
            f"tolerance={tolerance:.8f} "
            f"{'PASS' if passed else 'FAIL'}"
        )

        if not passed:
            failures.append(column)

    if failures:
        raise AssertionError(
            "Enabled replay failed for: " + ", ".join(failures)
        )

    print("D1 enabled replay: ALL CHECKS PASSED")


def build_report(enabled, disabled):
    reports = []

    for zone in ZONE_IDS:
        a = enabled[enabled["room_id"] == zone].copy()
        b = disabled[disabled["room_id"] == zone].copy()

        a_pre = a[a["timestamp"] < END.isoformat()]
        b_pre = b[b["timestamp"] < END.isoformat()]

        a_end = a[a["timestamp"] == END.isoformat()].iloc[0]
        b_end = b[b["timestamp"] == END.isoformat()].iloc[0]

        reports.append({
            "room_id": zone,
            "precooling_hvac_energy_kwh": round(
                a_pre["hvac_power_w"].sum()
                * STEP_SECONDS / 3600000, 6
            ),
            "no_precooling_hvac_energy_kwh": round(
                b_pre["hvac_power_w"].sum()
                * STEP_SECONDS / 3600000, 6
            ),
            "precooling_cooling_energy_kwh_th": round(
                a_pre["hvac_cooling_power_kw"].sum()
                * STEP_SECONDS / 3600, 6
            ),
            "no_precooling_cooling_energy_kwh_th": round(
                b_pre["hvac_cooling_power_kw"].sum()
                * STEP_SECONDS / 3600, 6
            ),
            "temperature_at_0800_enabled": a_end["temperature"],
            "temperature_at_0800_disabled": b_end["temperature"],
            "temperature_benefit_c": round(
                b_end["temperature"] - a_end["temperature"], 3
            ),
        })

    return pd.DataFrame(reports)


def main():
    validate_paths()
    config, source = load_inputs()

    enabled = run_branch(
        config, source, precooling_enabled=True
    )

    disabled = run_branch(
        config, source, precooling_enabled=False
    )

    validate_enabled_replay(enabled, source)

    report = build_report(enabled, disabled)

    enabled.to_csv(OUTPUT_ENABLED, index=False)
    disabled.to_csv(OUTPUT_DISABLED, index=False)
    report.to_csv(OUTPUT_REPORT, index=False)

    print("D1 comparison datasets generated.")
    print("Enabled:", len(enabled), "records")
    print("Disabled:", len(disabled), "records")
    print("\nComparison report:")
    print(report.to_string(index=False))


if __name__ == "__main__":
    main()
