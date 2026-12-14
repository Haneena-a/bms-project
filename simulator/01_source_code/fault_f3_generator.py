import os
import pandas as pd
import yaml

from physics_model import RoomPhysics


INPUT_FILE = "output/data_normal_42d_RC_precision.csv"
OUTPUT_FILE = "output/data_v1_f3.csv"
GROUND_TRUTH_FILE = "output/ground_truth_v1_f3.csv"

STEP_SECONDS = 300

V1_START = pd.Timestamp("2026-01-22T00:00:00Z")
V1_END = pd.Timestamp("2026-02-05T00:00:00Z")

FAULT_START = pd.Timestamp("2026-01-22T00:00:00Z")
FAULT_END = pd.Timestamp("2026-01-22T02:00:00Z")

FAULT_ZONE = "Z3"
FAULT_FRACTION = 0.21


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():

    print("=" * 65)
    print("F3 UNNECESSARY HVAC OPERATION GENERATOR")
    print("=" * 65)

    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    # ---------------------------------------------------------
    # 1. Load configuration and normal dataset
    # ---------------------------------------------------------

    with open("building_config.yaml", "r") as f:
        config = yaml.safe_load(f)

    df = pd.read_csv(INPUT_FILE)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    require(len(df) == 36288, "Unexpected input row count.")

    required = {
        "timestamp", "sim_time", "room_id",
        "temperature", "outdoor_temperature",
        "temperature_setpoint", "person_count",
        "occupancy", "precooling_active",
        "hvac_schedule_enabled",
        "light_feedback", "hvac_command",
        "hvac_feedback", "hvac_command_fraction",
        "hvac_feedback_fraction", "hvac_power_w",
        "hvac_cooling_power_kw", "hvac_energy_kwh",
        "light_power_w", "light_energy_kwh",
        "total_power_w", "total_energy_kwh",
        "energy_kwh"
    }

    require(
        required.issubset(df.columns),
        f"Missing columns: {sorted(required - set(df.columns))}"
    )

    df = df.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    # ---------------------------------------------------------
    # 2. Select Z3 and validate the fault window
    # ---------------------------------------------------------

    zone_mask = df["room_id"] == FAULT_ZONE

    zone = df.loc[zone_mask].copy()
    zone = zone.sort_values("sim_time").reset_index(drop=True)

    event_mask = (
        (zone["timestamp"] >= FAULT_START) &
        (zone["timestamp"] < FAULT_END)
    )

    event = zone.loc[event_mask]

    require(len(event) == 24, "Expected 24 fault samples.")

    require(
        (event["person_count"] == 0).all(),
        "Z3 must be unoccupied during F3."
    )

    require(
        (event["hvac_schedule_enabled"] == 0).all(),
        "HVAC schedule must be disabled during F3."
    )

    require(
        (event["precooling_active"] == 0).all(),
        "F3 must not overlap with pre-cooling."
    )

    require(
        (event["hvac_command"] == "OFF").all(),
        "Natural HVAC command must be OFF before F3."
    )

    require(
        (event["hvac_feedback"] == "OFF").all(),
        "Natural HVAC feedback must be OFF before F3."
    )

    # ---------------------------------------------------------
    # 3. Counterfactual thermal replay: baseline vs F3
    # ---------------------------------------------------------

    room_config = next(
        r for r in config["rooms"]
        if r["id"] == FAULT_ZONE
    )

    baseline_physics = RoomPhysics(room_config)
    fault_physics = RoomPhysics(room_config)

    original_temperature = zone["temperature"].to_numpy(
        dtype=float,
        copy=True
    )

    baseline_temperature = []
    fault_temperature = []
    temperature_delta = []

    fault_hvac_fraction = []
    fault_hvac_power = []
    fault_cooling_kw = []

    for _, row in zone.iterrows():

        timestamp = row["timestamp"]

        is_fault = (
            FAULT_START <= timestamp < FAULT_END
        )

        occupancy = int(row["person_count"])
        outdoor_temperature = float(row["outdoor_temperature"])
        setpoint = float(row["temperature_setpoint"])
        light_on = row["light_feedback"] == "ON"

        # Natural HVAC command from the baseline trajectory
        baseline_fraction = (
            baseline_physics.calculate_hvac_fraction(
                setpoint=setpoint,
                modulation_band_c=2.0,
                enabled=bool(row["hvac_schedule_enabled"])
            )
        )

        # Baseline thermal evolution
        baseline_temp = baseline_physics.update_temperature(
            outdoor_temperature=outdoor_temperature,
            occupancy=occupancy,
            hvac_on=baseline_fraction > 0.0,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=baseline_fraction,
            light_on=light_on
        )

        # Fault trajectory:
        # Apply F3 only during the selected fault window.
        actual_fraction = (
            FAULT_FRACTION if is_fault
            else baseline_fraction
        )

        fault_temp = fault_physics.update_temperature(
            outdoor_temperature=outdoor_temperature,
            occupancy=occupancy,
            hvac_on=actual_fraction > 0.0,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=actual_fraction,
            light_on=light_on
        )

        baseline_temperature.append(baseline_temp)
        fault_temperature.append(fault_temp)

        temperature_delta.append(
            fault_temp - baseline_temp
        )

        fault_hvac_fraction.append(actual_fraction)

        # Cooling power delivered by the fault trajectory
        fault_physics.calculate_power(
            hvac_on=actual_fraction > 0.0,
            light_on=light_on,
            hvac_fraction=actual_fraction
        )

        fault_hvac_power.append(fault_physics.hvac_power)

        fault_cooling_kw.append(
            fault_physics.last_cooling_w / 1000.0
        )

    # ---------------------------------------------------------
    # 4. Preserve original temperature and add thermal impact
    # ---------------------------------------------------------

    zone["temperature"] = [
        round(original + delta, 3)
        for original, delta in zip(
            original_temperature,
            temperature_delta
        )
    ]

    # ---------------------------------------------------------
    # 5. Inject HVAC electrical and cooling changes
    # ---------------------------------------------------------

    fault_mask = (
        (zone["timestamp"] >= FAULT_START) &
        (zone["timestamp"] < FAULT_END)
    )

    # Preserve all original HVAC values outside the fault.
    zone.loc[fault_mask, "hvac_command"] = "ON"
    zone.loc[fault_mask, "hvac_feedback"] = "ON"

    zone.loc[
        fault_mask, "hvac_command_fraction"
    ] = FAULT_FRACTION

    zone.loc[
        fault_mask, "hvac_feedback_fraction"
    ] = FAULT_FRACTION

    zone.loc[
        fault_mask, "hvac_power_w"
    ] = [
        round(x, 2)
        for x, mask in zip(fault_hvac_power, fault_mask)
        if mask
    ]

    zone.loc[
        fault_mask, "hvac_cooling_power_kw"
    ] = [
        round(x, 3)
        for x, mask in zip(fault_cooling_kw, fault_mask)
        if mask
    ]

    # ---------------------------------------------------------
    # 6. Update cumulative energy using additional consumption
    # ---------------------------------------------------------

    zone = zone.sort_values(
        "sim_time"
    ).reset_index(drop=True)

    original_hvac_power = pd.to_numeric(
        zone["hvac_power_w"]
    ).copy()

    # The original values were replaced during F3.
    # Reconstruct the original baseline power for the fault rows.
    rated_power = (
        float(room_config["hvac"]["rated_power_kw"]) * 1000
    )

    original_fault_power = (
        zone.loc[fault_mask, "hvac_power_w"].copy()
    )

    # F3 candidates were validated to have natural HVAC OFF.
    zone.loc[fault_mask, "hvac_power_w"] = 0.0

    baseline_hvac_power = zone["hvac_power_w"].copy()

    zone.loc[fault_mask, "hvac_power_w"] = original_fault_power

    additional_power = (
        zone["hvac_power_w"] - baseline_hvac_power
    ).clip(lower=0.0)

    additional_energy = (
        additional_power * STEP_SECONDS / 3600000
    )

    cumulative_extra_energy = additional_energy.cumsum()

    zone["hvac_energy_kwh"] = (
        zone["hvac_energy_kwh"] + cumulative_extra_energy
    ).round(5)

    zone["total_power_w"] = (
        zone["light_power_w"] + zone["hvac_power_w"]
    ).round(2)

    zone["total_energy_kwh"] = (
        zone["total_energy_kwh"] + cumulative_extra_energy
    ).round(5)

    zone["energy_kwh"] = zone["total_energy_kwh"]

    # ---------------------------------------------------------
    # 7. Replace Z3 in the complete dataset
    # ---------------------------------------------------------

    df = df[df["room_id"] != FAULT_ZONE].copy()

    df = pd.concat(
        [df, zone],
        ignore_index=True
    )

    # ---------------------------------------------------------
    # 7. Extract V1
    # ---------------------------------------------------------

    v1 = df[
        (df["timestamp"] >= V1_START) &
        (df["timestamp"] < V1_END)
    ].copy()

    v1 = v1.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    require(len(v1) == 12096, "V1 must contain 12096 records.")

    affected = v1[
        (v1["room_id"] == FAULT_ZONE) &
        (v1["timestamp"] >= FAULT_START) &
        (v1["timestamp"] < FAULT_END)
    ]

    require(len(affected) == 24, "Incorrect affected sample count.")

    require(
        (affected["person_count"] == 0).all(),
        "Occupancy changed during F3."
    )

    require(
        (affected["hvac_command"] == "ON").all(),
        "F3 command must be ON."
    )

    require(
        (affected["hvac_feedback"] == "ON").all(),
        "F3 feedback must be ON."
    )

    require(
        (affected["hvac_feedback_fraction"] == FAULT_FRACTION).all(),
        "Incorrect F3 HVAC fraction."
    )

    rated_power = (
        float(room_config["hvac"]["rated_power_kw"]) * 1000
    )

    expected_power = rated_power * FAULT_FRACTION

    require(
        (affected["hvac_power_w"] - expected_power).abs().max() < 0.01,
        "Incorrect F3 electrical power."
    )

    # ---------------------------------------------------------
    # 8. Verify unaffected zones
    # ---------------------------------------------------------

    original_v1 = pd.read_csv(INPUT_FILE)
    original_v1["timestamp"] = pd.to_datetime(
        original_v1["timestamp"], utc=True
    )

    original_unaffected = original_v1[
        (original_v1["room_id"] != FAULT_ZONE) &
        (original_v1["timestamp"] >= V1_START) &
        (original_v1["timestamp"] < V1_END)
    ].sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    generated_unaffected = v1[
        v1["room_id"] != FAULT_ZONE
    ].sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    pd.testing.assert_frame_equal(
        original_unaffected,
        generated_unaffected,
        check_dtype=False
    )
    # ---------------------------------------------------------
    # 8.1 Verify Z3 baseline preservation outside F3
    # ---------------------------------------------------------

    original_z3_v1 = original_v1[
        (original_v1["room_id"] == FAULT_ZONE) &
        (original_v1["timestamp"] >= V1_START) &
        (original_v1["timestamp"] < V1_END)
    ].sort_values("sim_time").reset_index(drop=True)

    generated_z3_v1 = v1[
        v1["room_id"] == FAULT_ZONE
    ].sort_values("sim_time").reset_index(drop=True)

    outside_fault = ~(
        (generated_z3_v1["timestamp"] >= FAULT_START) &
        (generated_z3_v1["timestamp"] < FAULT_END)
    )

    # Operational and electrical values must remain unchanged.
    preserved_columns = [
        "light_command",
        "light_feedback",
        "light_power_w",
        "light_energy_kwh",
        "hvac_command",
        "hvac_feedback",
        "hvac_command_fraction",
        "hvac_feedback_fraction",
        "hvac_power_w",
        "hvac_cooling_power_kw"
    ]

    for column in preserved_columns:
        original_values = (
            original_z3_v1.loc[outside_fault, column]
            .reset_index(drop=True)
        )

        generated_values = (
            generated_z3_v1.loc[outside_fault, column]
            .reset_index(drop=True)
        )

        require(
            original_values.equals(generated_values),
            f"Z3 baseline changed outside F3: {column}"
        )


    # Before the fault, compare against the complete 42-day baseline.
    original_z3_full = original_v1[
        original_v1["room_id"] == FAULT_ZONE
    ].sort_values("sim_time").reset_index(drop=True)

    generated_z3_full = zone[
        zone["room_id"] == FAULT_ZONE
    ].sort_values("sim_time").reset_index(drop=True)

    require(
        len(original_z3_full) == len(generated_z3_full),
        "Full Z3 dataset length mismatch."
    )

    require(
        original_z3_full["timestamp"].equals(
            generated_z3_full["timestamp"]
        ),
        "Full Z3 timestamps mismatch."
    )

    before_fault_full = (
        generated_z3_full["timestamp"] < FAULT_START
    )

    pre_fault_temperature_error = (
        generated_z3_full.loc[
            before_fault_full, "temperature"
        ].to_numpy()
        -
        original_z3_full.loc[
            before_fault_full, "temperature"
        ].to_numpy()
    )

    require(
        len(pre_fault_temperature_error) > 0,
        "No pre-fault samples available for validation."
    )

    require(
        abs(pre_fault_temperature_error).max() < 0.002,
        "Z3 temperature changed before F3."
    )

    # After the fault, the thermal effect should persist.
    after_fault = (
        generated_z3_v1["timestamp"] >= FAULT_END
    )

    post_fault_temperature_difference = (
        generated_z3_v1.loc[after_fault, "temperature"].to_numpy()
        - original_z3_v1.loc[after_fault, "temperature"].to_numpy()
    )

    require(
        abs(post_fault_temperature_difference).max() > 0.1,
        "Expected thermal impact after F3 was not detected."
    )

    print("Z3 operational preservation: PASS")
    print("Pre-fault temperature preservation: PASS")
    print(
        "Maximum post-fault temperature difference:",
        round(abs(post_fault_temperature_difference).max(), 4),
        "C"
    )

    # Additional energy expected from 2 hours at 1050 W.
    expected_extra_energy = (
        expected_power * 2.0 / 1000.0
    )

    actual_extra_energy = (
        generated_z3_v1.iloc[-1]["hvac_energy_kwh"]
        - original_z3_v1.iloc[-1]["hvac_energy_kwh"]
    )

    require(
        abs(actual_extra_energy - expected_extra_energy) < 0.001,
        "Incorrect cumulative additional HVAC energy."
    )

    print(
        "Additional HVAC energy:",
        round(actual_extra_energy, 5),
        "kWh"
    )


    # ---------------------------------------------------------
    # 9. Validate power and energy
    # ---------------------------------------------------------

    power_error = (
        v1["total_power_w"]
        - v1["light_power_w"]
        - v1["hvac_power_w"]
    ).abs().max()

    require(power_error < 0.01, "Power balance validation failed.")

    require(
        (zone["hvac_energy_kwh"].diff().dropna() >= -1e-9).all(),
        "HVAC energy is not monotonic."
    )

    require(
        (zone["total_energy_kwh"].diff().dropna() >= -1e-9).all(),
        "Total energy is not monotonic."
    )

    # ---------------------------------------------------------
    # 10. Ground Truth
    # ---------------------------------------------------------

    ground_truth = pd.DataFrame([{
        "event_id": "F3_V1_001",
        "fault_type": "F3",
        "room_id": FAULT_ZONE,
        "start_time": FAULT_START.isoformat(),
        "end_time": FAULT_END.isoformat(),
        "duration_hours": 2.0,
        "affected_records": len(affected),
        "occupancy": 0,
        "hvac_schedule_enabled": 0,
        "hvac_command": "ON",
        "hvac_feedback": "ON",
        "hvac_feedback_fraction": FAULT_FRACTION,
        "hvac_power_w": expected_power,
        "hvac_cooling_power_kw": (
            float(room_config["hvac"]["cooling_capacity_kw"])
            * FAULT_FRACTION
        ),
        "description": (
            "HVAC operates unnecessarily in an unoccupied zone "
            "outside the scheduled operating and pre-cooling periods."
        )
    }])

    # ---------------------------------------------------------
    # 11. Save outputs
    # ---------------------------------------------------------

    v1.to_csv(OUTPUT_FILE, index=False)
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False)

    affected_zone = v1[v1["room_id"] == FAULT_ZONE]

    print("\nF3 GENERATION COMPLETED")
    print("=" * 65)
    print("Output:", OUTPUT_FILE)
    print("Ground truth:", GROUND_TRUTH_FILE)
    print("V1 records:", len(v1))
    print("Affected records:", len(affected))
    print("Fault duration: 2 hours")
    print("HVAC fraction:", FAULT_FRACTION)
    print("Electrical power:", expected_power, "W")
    print("Cooling power:", round(expected_power * 3 / 1000, 3), "kW")
    print(
        "Temperature at fault start:",
        affected_zone.iloc[0]["temperature"]
    )
    print(
        "Temperature at fault end:",
        affected_zone.iloc[-1]["temperature"]
    )
    print("Maximum power balance error:", power_error)
    print("Unaffected zones unchanged: PASS")
    print("F3 validation: PASS")


if __name__ == "__main__":
    main()
