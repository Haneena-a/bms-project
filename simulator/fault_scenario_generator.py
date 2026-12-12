import os
import yaml
import pandas as pd

from physics_model import RoomPhysics


# ============================================================
# CONFIGURATION
# ============================================================

INPUT_FILE = "output/data_normal_42d_RC_precision.csv"

OUTPUT_FILE = "output/data_v1_f4.csv"
GROUND_TRUTH_FILE = "output/ground_truth_v1_f4.csv"

STEP_SECONDS = 300
MODULATION_BAND_C = 2.0

# V1: weeks 4 and 5
V1_START = pd.Timestamp("2026-01-22T00:00:00Z")
V1_END = pd.Timestamp("2026-02-05T00:00:00Z")

# F4: 24-hour event in Z2
FAULT_START = pd.Timestamp("2026-01-28T10:45:00Z")
FAULT_END = pd.Timestamp("2026-01-29T10:45:00Z")

FAULT_ZONE = "Z2"
COP_FACTOR_FAULT = 0.60


# ============================================================
# HELPERS
# ============================================================

def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():

    print("=" * 65)
    print("F4 FAULT SCENARIO GENERATOR")
    print("=" * 65)

    # --------------------------------------------------------
    # 1. Prevent accidental overwriting
    # --------------------------------------------------------

    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    # --------------------------------------------------------
    # 2. Load configuration and normal dataset
    # --------------------------------------------------------

    with open("building_config.yaml", "r") as f:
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
        len(df) == 36288,
        f"Expected 36288 input rows, got {len(df)}"
    )

    require(
        set(df["room_id"].unique()) == {"Z1", "Z2", "Z3"},
        "Unexpected room IDs in input dataset."
    )

    # --------------------------------------------------------
    # 3. Validate event and V1 boundaries
    # --------------------------------------------------------

    require(
        V1_START < FAULT_START < FAULT_END <= V1_END,
        "Fault interval is outside V1."
    )

    duration_hours = (
        FAULT_END - FAULT_START
    ).total_seconds() / 3600

    require(
        12 <= duration_hours <= 48,
        "F4 duration must be between 12 and 48 hours."
    )

    require(
        any(r["id"] == FAULT_ZONE for r in config["rooms"]),
        "Fault zone is not configured."
    )

    print("Input dataset: PASS")
    print("V1 boundaries: PASS")
    print("Fault duration:", duration_hours, "hours")

    # --------------------------------------------------------
    # 4. Replay Z2 from the beginning of the simulation
    # --------------------------------------------------------

    z2 = df[df["room_id"] == FAULT_ZONE].copy()
    z2 = z2.sort_values("sim_time").reset_index(drop=True)

    require(
        len(z2) == 12096,
        "Z2 must contain 12096 records."
    )

    room_config = next(
        r for r in config["rooms"]
        if r["id"] == FAULT_ZONE
    )

    physics = RoomPhysics(room_config)

    energy_light = 0.0
    energy_hvac = 0.0
    energy_total = 0.0

    z2_records = []

    for _, row in z2.iterrows():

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
        # Before F4: preserve the original command.
        # During and after F4: let the controller respond
        # to the new simulated indoor temperature.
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

        hvac_on = requested_fraction > 0.0

        # Normal device feedback follows the command.
        hvac_feedback = hvac_on

        # ----------------------------------------------------
        # F4 degradation
        # ----------------------------------------------------

        fault_active = (
            FAULT_START <= current_time < FAULT_END
        )

        cop_factor = (
            COP_FACTOR_FAULT if fault_active else 1.0
        )

        (
            electrical_fraction,
            actual_cooling_fraction,
            actual_cop
        ) = physics.calculate_hvac_performance(
            requested_cooling_fraction=requested_fraction,
            cop_factor=cop_factor
        )

        # Actual delivered cooling is the HVAC feedback fraction.
        feedback_fraction = actual_cooling_fraction

        # ----------------------------------------------------
        # Thermal model
        #
        # Use actual delivered cooling, not requested cooling.
        # ----------------------------------------------------

        temperature = physics.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=occupancy_count,
            hvac_on=hvac_feedback,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=actual_cooling_fraction,
            light_on=light_on
        )

        # ----------------------------------------------------
        # Electrical power
        #
        # calculate_power expects the actual electrical
        # fraction here, not the command fraction.
        # ----------------------------------------------------

        total_power = physics.calculate_power(
            hvac_on=hvac_feedback,
            light_on=light_on,
            hvac_fraction=electrical_fraction
        )

        hvac_power = physics.hvac_power
        light_power = physics.light_power

        cooling_power_kw = (
            physics.last_cooling_w / 1000.0
        )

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
            feedback_fraction
        )

        record["light_power_w"] = round(light_power, 2)

        record["hvac_power_w"] = round(hvac_power, 2)

        record["hvac_cooling_power_kw"] = round(
            cooling_power_kw, 3
        )

        record["total_power_w"] = round(total_power, 2)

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

        z2_records.append(record)

    z2_result = pd.DataFrame(z2_records)

    print("Z2 thermal replay: COMPLETED")

    # --------------------------------------------------------
    # 5. Preserve Z1 and Z3 exactly as in the normal dataset
    # --------------------------------------------------------

    unaffected = df[
        df["room_id"] != FAULT_ZONE
    ].copy()

    combined = pd.concat(
        [unaffected, z2_result],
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
        len(v1) == 12096,
        f"V1 expected 12096 rows, got {len(v1)}"
    )

    counts = v1.groupby("room_id").size().to_dict()

    for zone in ("Z1", "Z2", "Z3"):
        require(
            counts.get(zone) == 4032,
            f"{zone} expected 4032 rows."
        )

    require(
        not v1.duplicated(
            subset=["room_id", "sim_time"]
        ).any(),
        "Duplicate timestamps detected."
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

    # --------------------------------------------------------
    # 9. Ground truth
    # --------------------------------------------------------

    event_rows = v1[
        (v1["room_id"] == FAULT_ZONE) &
        (v1["timestamp"] >= FAULT_START) &
        (v1["timestamp"] < FAULT_END)
    ]

    require(
        len(event_rows) == 288,
        f"Expected 288 affected records, got {len(event_rows)}"
    )

    active_samples = int(
        (event_rows["hvac_feedback"] == "ON").sum()
    )

    nominal_cop = float(
        room_config["hvac"]["cop_nominal"]
    )

    ground_truth = pd.DataFrame([{
        "event_id": "F4_V1_001",
        "fault_type": "F4",
        "room_id": FAULT_ZONE,
        "start_time": FAULT_START.isoformat(),
        "end_time": FAULT_END.isoformat(),
        "duration_hours": duration_hours,
        "affected_records": len(event_rows),
        "hvac_active_samples": active_samples,
        "cop_nominal": nominal_cop,
        "cop_fault": nominal_cop * COP_FACTOR_FAULT,
        "cop_factor": COP_FACTOR_FAULT,
        "description": (
            "HVAC efficiency degradation: COP reduced to "
            "60% of nominal value. Electrical power is limited "
            "to rated capacity; actual cooling is calculated "
            "from the degraded COP."
        )
    }])

    # --------------------------------------------------------
    # 10. Save outputs without overwriting existing files
    # --------------------------------------------------------

    v1.to_csv(OUTPUT_FILE, index=False)
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False)

    # --------------------------------------------------------
    # 11. Final report
    # --------------------------------------------------------

    print("\n" + "=" * 65)
    print("F4 GENERATION COMPLETED")
    print("=" * 65)

    print("Output:", OUTPUT_FILE)
    print("Ground truth:", GROUND_TRUTH_FILE)

    print("\nV1 records:", len(v1))
    print("Z1 records:", counts["Z1"])
    print("Z2 records:", counts["Z2"])
    print("Z3 records:", counts["Z3"])

    print("\nFault zone:", FAULT_ZONE)
    print("Fault start:", FAULT_START)
    print("Fault end:", FAULT_END)
    print("Fault duration:", duration_hours, "hours")
    print("Affected records:", len(event_rows))
    print("HVAC active samples during fault:", active_samples)

    print("\nCOP nominal:", nominal_cop)
    print("COP during fault:", nominal_cop * COP_FACTOR_FAULT)

    print("\nUnaffected zones unchanged: PASS")
    print("V1 structure validation: PASS")
    print("Ground truth validation: PASS")
    print("F4 GENERATOR: PASS")


if __name__ == "__main__":
    main()
