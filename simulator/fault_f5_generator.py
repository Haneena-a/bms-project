import os
import yaml
import pandas as pd

from physics_model import RoomPhysics


# ============================================================
# CONFIGURATION
# ============================================================

INPUT_FILE = "output/data_normal_42d_RC_precision.csv"

OUTPUT_FILE = "output/data_v1_f5_corrected.csv"
GROUND_TRUTH_FILE = "output/ground_truth_v1_f5_corrected.csv"

CONFIG_FILE = "building_config.yaml"

STEP_SECONDS = 300
MODULATION_BAND_C = 2.0

# V1: weeks 4 and 5
V1_START = pd.Timestamp("2026-01-22T00:00:00Z")
V1_END = pd.Timestamp("2026-02-05T00:00:00Z")

# F5: six-hour cooling-capacity degradation in Z3
FAULT_START = pd.Timestamp("2026-01-26T07:00:00Z")
FAULT_END = pd.Timestamp("2026-01-26T13:00:00Z")

FAULT_ZONE = "Z3"
COOLING_CAPACITY_FACTOR_FAULT = 0.50

EXPECTED_INPUT_ROWS = 36288
EXPECTED_ZONE_ROWS = 12096
EXPECTED_V1_ROWS = 12096
EXPECTED_V1_ZONE_ROWS = 4032
EXPECTED_FAULT_ROWS = 72


# ============================================================
# HELPERS
# ============================================================

def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():

    print("=" * 70)
    print("F5 FAULT SCENARIO GENERATOR")
    print("=" * 70)

    # --------------------------------------------------------
    # 1. Prevent accidental overwriting
    # --------------------------------------------------------

    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    require(
        os.path.isfile(INPUT_FILE),
        f"Input file not found: {INPUT_FILE}"
    )

    require(
        os.path.isfile(CONFIG_FILE),
        f"Configuration file not found: {CONFIG_FILE}"
    )

    # --------------------------------------------------------
    # 2. Load configuration and normal dataset
    # --------------------------------------------------------

    with open(CONFIG_FILE, "r") as f:
        config = yaml.safe_load(f)

    df = pd.read_csv(INPUT_FILE)

    required_columns = {
        "sim_time",
        "timestamp",
        "room_id",
        "temperature",
        "outdoor_temperature",
        "temperature_setpoint",
        "person_count",
        "hvac_schedule_enabled",
        "light_feedback",
        "hvac_command_fraction",
        "light_power_w",
        "light_energy_kwh",
        "hvac_power_w",
        "hvac_cooling_power_kw",
        "hvac_energy_kwh",
        "total_power_w",
        "total_energy_kwh",
        "energy_kwh",
    }

    missing = required_columns - set(df.columns)

    require(
        not missing,
        f"Missing required columns: {sorted(missing)}"
    )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True
    )

    df = df.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    require(
        len(df) == EXPECTED_INPUT_ROWS,
        f"Expected {EXPECTED_INPUT_ROWS} input rows, got {len(df)}"
    )

    require(
        set(df["room_id"].unique()) == {"Z1", "Z2", "Z3"},
        "Unexpected room IDs in input dataset."
    )

    require(
        not df.duplicated(
            subset=["room_id", "sim_time"]
        ).any(),
        "Duplicate room_id/sim_time records in input."
    )

    require(
        not df.isna().any().any(),
        "Input dataset contains missing values."
    )

    # --------------------------------------------------------
    # 3. Validate V1 and fault boundaries
    # --------------------------------------------------------

    require(
        V1_START < FAULT_START < FAULT_END <= V1_END,
        "Fault interval is outside V1."
    )

    duration_hours = (
        FAULT_END - FAULT_START
    ).total_seconds() / 3600

    require(
        4 <= duration_hours <= 10,
        "F5 duration must be between 4 and 10 hours."
    )

    require(
        duration_hours == 6,
        "Unexpected F5 duration."
    )

    room_config = next(
        (
            room for room in config["rooms"]
            if room["id"] == FAULT_ZONE
        ),
        None
    )

    require(
        room_config is not None,
        f"{FAULT_ZONE} is not configured."
    )

    nominal_cop = float(
        room_config["hvac"]["cop_nominal"]
    )

    rated_power_w = (
        float(room_config["hvac"]["rated_power_kw"]) * 1000.0
    )

    nominal_capacity_w = (
        float(room_config["hvac"]["cooling_capacity_kw"]) * 1000.0
    )

    fault_capacity_w = (
        nominal_capacity_w * COOLING_CAPACITY_FACTOR_FAULT
    )

    require(
        nominal_cop > 0,
        "Nominal COP must be positive."
    )

    require(
        0 < COOLING_CAPACITY_FACTOR_FAULT <= 1,
        "Invalid cooling capacity factor."
    )

    require(
        abs(nominal_capacity_w - rated_power_w * nominal_cop) <= 1.0,
        "Nominal cooling capacity is inconsistent with rated power and COP."
    )

    print("Input dataset: PASS")
    print("V1 boundaries: PASS")
    print("Fault duration:", duration_hours, "hours")
    print("Fault zone:", FAULT_ZONE)
    print("Nominal cooling capacity:", nominal_capacity_w, "W")
    print("Fault cooling capacity:", fault_capacity_w, "W")
    print("Rated electrical power:", rated_power_w, "W")
    print("Nominal COP:", nominal_cop)

    # --------------------------------------------------------
    # 4. Replay Z3 from the beginning of the simulation
    # --------------------------------------------------------

    z3 = df[df["room_id"] == FAULT_ZONE].copy()

    z3 = z3.sort_values(
        "sim_time"
    ).reset_index(drop=True)

    require(
        len(z3) == EXPECTED_ZONE_ROWS,
        f"Z3 must contain {EXPECTED_ZONE_ROWS} records."
    )

    physics = RoomPhysics(room_config)

    energy_light = 0.0
    energy_hvac = 0.0
    energy_total = 0.0

    z3_records = []

    for _, row in z3.iterrows():

        current_time = row["timestamp"]

        outdoor = float(row["outdoor_temperature"])
        occupancy_count = int(row["person_count"])
        setpoint = float(row["temperature_setpoint"])

        schedule_enabled = bool(
            int(row["hvac_schedule_enabled"])
        )

        light_on = row["light_feedback"] == "ON"

        # ----------------------------------------------------
        # Controller
        #
        # Before F5: preserve the original command.
        # During and after F5: let the controller respond
        # to the simulated indoor temperature.
        # ----------------------------------------------------

        if current_time < FAULT_START:

            requested_fraction = float(
                row["hvac_command_fraction"]
            )

        else:

            requested_fraction = (
                physics.calculate_hvac_fraction(
                    setpoint=setpoint,
                    modulation_band_c=MODULATION_BAND_C,
                    enabled=schedule_enabled
                )
            )

        require(
            0.0 <= requested_fraction <= 1.0,
            f"Invalid HVAC request at {current_time}"
        )

        hvac_on = requested_fraction > 0.0

        # Normal device feedback follows the command.
        hvac_feedback = hvac_on

        # ----------------------------------------------------
        # F5 capacity degradation
        #
        # F5 reduces maximum cooling capacity.
        # Nominal COP remains unchanged.
        # ----------------------------------------------------

        fault_active = (
            FAULT_START <= current_time < FAULT_END
        )

        requested_cooling_w = (
            nominal_capacity_w * requested_fraction
        )

        available_capacity_w = (
            fault_capacity_w if fault_active
            else nominal_capacity_w
        )

        actual_cooling_w = min(
            requested_cooling_w,
            available_capacity_w
        )

        actual_cooling_fraction = (
            actual_cooling_w / nominal_capacity_w
        )

        # Electrical power follows actual delivered cooling.
        electrical_power_w = (
            actual_cooling_w / nominal_cop
        )

        electrical_fraction = (
            electrical_power_w / rated_power_w
        )

        # ----------------------------------------------------
        # Thermal model
        # The capacity limit has already been applied.
        # Do not apply a second capacity reduction here.
        # ----------------------------------------------------

        temperature = physics.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=occupancy_count,
            hvac_on=hvac_feedback,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=actual_cooling_fraction,
            cooling_capacity_factor=1.0,
            light_on=light_on
        )

        # ----------------------------------------------------
        # Electrical power
        # ----------------------------------------------------

        total_power = physics.calculate_power(
            hvac_on=hvac_feedback,
            light_on=light_on,
            hvac_fraction=electrical_fraction
        )

        hvac_power = physics.hvac_power
        light_power = physics.light_power

        cooling_power_kw = actual_cooling_w / 1000.0

        # ----------------------------------------------------
        # Cumulative energy counters
        # ----------------------------------------------------

        energy_light += (
            light_power * STEP_SECONDS / 3600000
        )

        energy_hvac += (
            hvac_power * STEP_SECONDS / 3600000
        )

        energy_total += (
            total_power * STEP_SECONDS / 3600000
        )

        # ----------------------------------------------------
        # Update output record
        # ----------------------------------------------------

        record = row.to_dict()

        record["temperature"] = round(temperature, 3)

        record["hvac_command"] = (
            "ON" if hvac_on else "OFF"
        )

        record["hvac_feedback"] = (
            "ON" if hvac_feedback else "OFF"
        )

        record["hvac_command_fraction"] = (
            requested_fraction
        )

        record["hvac_feedback_fraction"] = (
            actual_cooling_fraction
        )

        record["light_power_w"] = round(
            light_power, 2
        )

        record["hvac_power_w"] = round(
            hvac_power, 2
        )

        record["hvac_cooling_power_kw"] = round(
            cooling_power_kw, 3
        )

        record["total_power_w"] = round(
            total_power, 2
        )

        record["light_energy_kwh"] = round(
            energy_light, 5
        )

        record["hvac_energy_kwh"] = round(
            energy_hvac, 5
        )

        record["total_energy_kwh"] = round(
            energy_total, 5
        )

        record["energy_kwh"] = round(
            energy_total, 5
        )

        z3_records.append(record)

    z3_result = pd.DataFrame(z3_records)

    print("Z3 thermal replay: COMPLETED")

    # --------------------------------------------------------
    # 5. Preserve Z1 and Z2 exactly as in the normal dataset
    # --------------------------------------------------------

    unaffected = df[
        df["room_id"] != FAULT_ZONE
    ].copy()

    combined = pd.concat(
        [unaffected, z3_result],
        ignore_index=True
    )

    # --------------------------------------------------------
    # 6. Extract V1 only
    # --------------------------------------------------------

    v1 = combined[
        (combined["timestamp"] >= V1_START) &
        (combined["timestamp"] < V1_END)
    ].copy()

    v1 = v1.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    # --------------------------------------------------------
    # 7. Structural validation
    # --------------------------------------------------------

    require(
        len(v1) == EXPECTED_V1_ROWS,
        f"V1 expected {EXPECTED_V1_ROWS} rows, got {len(v1)}"
    )

    counts = v1.groupby("room_id").size().to_dict()

    for zone in ("Z1", "Z2", "Z3"):
        require(
            counts.get(zone) == EXPECTED_V1_ZONE_ROWS,
            f"{zone} expected {EXPECTED_V1_ZONE_ROWS} rows."
        )

    require(
        not v1.duplicated(
            subset=["room_id", "sim_time"]
        ).any(),
        "Duplicate timestamps detected in V1."
    )

    require(
        not v1.isna().any().any(),
        "Missing values detected in V1."
    )

    # --------------------------------------------------------
    # 8. Validate unaffected zones are unchanged
    # --------------------------------------------------------

    original_unaffected = df[
        (df["room_id"] != FAULT_ZONE) &
        (df["timestamp"] >= V1_START) &
        (df["timestamp"] < V1_END)
    ].reset_index(drop=True)

    generated_unaffected = v1[
        v1["room_id"] != FAULT_ZONE
    ].reset_index(drop=True)

    pd.testing.assert_frame_equal(
        original_unaffected,
        generated_unaffected,
        check_dtype=False
    )

    print("Z1 and Z2 unchanged: PASS")

    # --------------------------------------------------------
    # 9. Validate F5 event
    # --------------------------------------------------------

    event_rows = v1[
        (v1["room_id"] == FAULT_ZONE) &
        (v1["timestamp"] >= FAULT_START) &
        (v1["timestamp"] < FAULT_END)
    ].copy()

    require(
        len(event_rows) == EXPECTED_FAULT_ROWS,
        f"Expected {EXPECTED_FAULT_ROWS} affected records, "
        f"got {len(event_rows)}"
    )

    require(
        (event_rows["hvac_feedback"] == "ON").all(),
        "HVAC must remain active throughout the selected F5 event."
    )

    requested_cooling_w = (
        event_rows["hvac_command_fraction"] * nominal_capacity_w
    )

    expected_actual_cooling_w = requested_cooling_w.clip(
        upper=fault_capacity_w
    )

    expected_feedback = (
        expected_actual_cooling_w / nominal_capacity_w
    )

    feedback_error = (
        event_rows["hvac_feedback_fraction"] - expected_feedback
    ).abs().max()

    require(
        feedback_error < 1e-9,
        f"Incorrect delivered cooling fraction. Max error: {feedback_error}"
    )

    expected_cooling_kw = expected_actual_cooling_w / 1000.0

    cooling_error = (
        event_rows["hvac_cooling_power_kw"] - expected_cooling_kw
    ).abs().max()

    require(
        cooling_error <= 0.0011,
        f"Cooling power does not match capped F5 capacity. "
        f"Max error: {cooling_error} kW"
    )

    expected_electrical_power = (
        expected_actual_cooling_w / nominal_cop
    )

    electrical_error = (
        event_rows["hvac_power_w"] - expected_electrical_power
    ).abs().max()

    require(
        electrical_error <= 0.011,
        f"Electrical power does not match delivered cooling / nominal COP. "
        f"Max error: {electrical_error} W"
    )

    require(
        event_rows["hvac_cooling_power_kw"].max()
        <= (fault_capacity_w / 1000.0) + 0.0011,
        "Delivered cooling exceeds the F5 maximum capacity."
    )

    # --------------------------------------------------------
    # 10. Ground truth
    # --------------------------------------------------------

    active_samples = int(
        (event_rows["hvac_feedback"] == "ON").sum()
    )

    ground_truth = pd.DataFrame([{
        "event_id": "F5_V1_001",
        "fault_type": "F5",
        "room_id": FAULT_ZONE,
        "start_time": FAULT_START.isoformat(),
        "end_time": FAULT_END.isoformat(),
        "duration_hours": duration_hours,
        "affected_records": len(event_rows),
        "hvac_active_samples": active_samples,
        "cooling_capacity_nominal_kw": nominal_capacity_w / 1000.0,
        "cooling_capacity_fault_kw": fault_capacity_w / 1000.0,
        "cooling_capacity_factor": COOLING_CAPACITY_FACTOR_FAULT,
        "rated_electrical_power_kw": rated_power_w / 1000.0,
        "cop_nominal": nominal_cop,
        "cop_fault": nominal_cop,
        "description": (
            "HVAC maximum cooling capacity reduced to 50% "
            "of nominal capacity. Nominal COP remains unchanged. "
            "Delivered cooling is limited by the available capacity, "
            "and electrical power is calculated from delivered "
            "cooling using the nominal COP."
        )
    }])

    # --------------------------------------------------------
    # 11. Save outputs without overwriting existing files
    # --------------------------------------------------------

    # Recheck immediately before saving.
    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    v1.to_csv(OUTPUT_FILE, index=False)
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False)

    # --------------------------------------------------------
    # 12. Final report
    # --------------------------------------------------------

    print("\n" + "=" * 70)
    print("F5 GENERATION COMPLETED")
    print("=" * 70)

    print("Output:", OUTPUT_FILE)
    print("Ground truth:", GROUND_TRUTH_FILE)
    print("V1 rows:", len(v1))
    print("Z3 rows:", counts["Z3"])
    print("F5 affected records:", len(event_rows))
    print("HVAC active samples:", active_samples)

    print(
        "Mean requested HVAC fraction:",
        round(event_rows["hvac_command_fraction"].mean(), 5)
    )

    print(
        "Mean delivered cooling fraction:",
        round(event_rows["hvac_feedback_fraction"].mean(), 5)
    )

    print(
        "Mean electrical power (W):",
        round(event_rows["hvac_power_w"].mean(), 2)
    )

    print(
        "Mean cooling power (kW):",
        round(event_rows["hvac_cooling_power_kw"].mean(), 4)
    )

    print(
        "Maximum temperature during event (C):",
        event_rows["temperature"].max()
    )

    print("\nAll F5 structural and physical checks: PASS")


if __name__ == "__main__":
    main()
