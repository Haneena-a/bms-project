import os
import yaml
import pandas as pd

from physics_model import RoomPhysics


# ============================================================
# F5 INDEPENDENT HIGH-LOAD STRESS TEST
# ============================================================

INPUT_FILE = "output/data_normal_42d_RC_precision.csv"
CONFIG_FILE = "building_config.yaml"

BASELINE_FILE = "output/f5_stress_baseline.csv"
FAULT_FILE = "output/f5_stress_fault.csv"
GROUND_TRUTH_FILE = "output/ground_truth_f5_stress.csv"

ZONE = "Z3"

START = pd.Timestamp("2026-01-26T07:00:00Z")
END = pd.Timestamp("2026-01-26T13:00:00Z")

STEP_SECONDS = 300
EXPECTED_ROWS = 72

INTERNAL_HEAT_GAIN_KW = 7.5

FAULT_CAPACITY_FACTOR = 0.50
MODULATION_BAND_C = 2.0

ENERGY_DIVISOR = 3600000.0


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def simulate_scenario(source, room_config, fault_active):
    """Run one independent six-hour thermal scenario."""

    physics = RoomPhysics(room_config)

    # Both scenarios must start from the same measured source state.
    physics.temperature = float(source["temperature"].iloc[0])
    initial_temperature = physics.temperature

    nominal_capacity_w = physics.cooling_capacity_w
    rated_power_w = physics.rated_hvac_power_w
    nominal_cop = physics.nominal_cop

    available_capacity_w = (
        nominal_capacity_w * FAULT_CAPACITY_FACTOR
        if fault_active else nominal_capacity_w
    )

    heat_gain_w = INTERNAL_HEAT_GAIN_KW * 1000.0

    energy_hvac = 0.0
    energy_light = 0.0
    energy_total = 0.0

    records = []

    for _, row in source.iterrows():

        # Temperature at the timestamp: beginning of this interval.
        temperature_at_timestamp = physics.temperature

        outdoor = float(row["outdoor_temperature"])
        occupancy = float(row["person_count"])
        setpoint = float(row["temperature_setpoint"])

        schedule_enabled = bool(
            int(row["hvac_schedule_enabled"])
        )

        light_on = row["light_feedback"] == "ON"

        # Recalculate demand independently for each scenario.
        requested_fraction = physics.calculate_hvac_fraction(
            setpoint=setpoint,
            modulation_band_c=MODULATION_BAND_C,
            enabled=schedule_enabled
        )

        requested_cooling_w = (
            nominal_capacity_w * requested_fraction
        )

        actual_cooling_w = min(
            requested_cooling_w,
            available_capacity_w
        )

        actual_cooling_fraction = (
            actual_cooling_w / nominal_capacity_w
        )

        electrical_power_w = actual_cooling_w / nominal_cop
        electrical_fraction = electrical_power_w / rated_power_w

        hvac_on = requested_fraction > 0.0

        # Electrical power and energy during this 5-minute interval.
        total_power_w = physics.calculate_power(
            hvac_on=hvac_on,
            light_on=light_on,
            hvac_fraction=electrical_fraction
        )

        hvac_power_w = physics.hvac_power
        light_power_w = physics.light_power

        energy_hvac += (
            hvac_power_w * STEP_SECONDS / ENERGY_DIVISOR
        )

        energy_light += (
            light_power_w * STEP_SECONDS / ENERGY_DIVISOR
        )

        energy_total += (
            total_power_w * STEP_SECONDS / ENERGY_DIVISOR
        )

        # Advance the thermal model to the next timestamp.
        physics.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=occupancy,
            hvac_on=hvac_on,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=actual_cooling_fraction,
            cooling_capacity_factor=1.0,
            light_on=light_on
        )

        # Same additional thermal load in baseline and F5.
        physics.temperature += (
            heat_gain_w * STEP_SECONDS
            / physics.thermal_capacity
        )

        temperature_next = physics.temperature

        record = row.to_dict()

        record["source_temperature"] = float(row["temperature"])
        record["scenario"] = (
            "F5_FAULT" if fault_active else "BASELINE"
        )

        record["initial_temperature_c"] = initial_temperature
        record["temperature"] = round(
            temperature_at_timestamp, 4
        )
        record["temperature_next"] = round(
            temperature_next, 4
        )

        record["internal_heat_gain_kw"] = INTERNAL_HEAT_GAIN_KW

        record["cooling_capacity_available_kw"] = (
            available_capacity_w / 1000.0
        )

        record["requested_cooling_kw"] = (
            requested_cooling_w / 1000.0
        )

        record["actual_cooling_kw"] = (
            actual_cooling_w / 1000.0
        )

        record["cop_actual"] = nominal_cop

        record["hvac_command"] = (
            "ON" if hvac_on else "OFF"
        )
        record["hvac_feedback"] = (
            "ON" if hvac_on else "OFF"
        )

        record["hvac_command_fraction"] = requested_fraction
        record["hvac_feedback_fraction"] = actual_cooling_fraction

        record["hvac_power_w"] = round(hvac_power_w, 3)
        record["light_power_w"] = round(light_power_w, 3)

        record["hvac_cooling_power_kw"] = round(
            actual_cooling_w / 1000.0, 5
        )

        record["total_power_w"] = round(total_power_w, 3)

        record["hvac_energy_kwh"] = round(energy_hvac, 7)
        record["light_energy_kwh"] = round(energy_light, 7)
        record["total_energy_kwh"] = round(energy_total, 7)
        record["energy_kwh"] = round(energy_total, 7)

        records.append(record)

    return pd.DataFrame(records)


def main():

    print("=" * 70)
    print("F5 INDEPENDENT HIGH-LOAD STRESS TEST")
    print("=" * 70)

    output_paths = [
        BASELINE_FILE,
        FAULT_FILE,
        GROUND_TRUTH_FILE
    ]

    for path in output_paths:
        require(
            not os.path.exists(path),
            f"Output already exists; refusing to overwrite: {path}"
        )

    require(os.path.isfile(INPUT_FILE), "Normal input dataset not found.")
    require(os.path.isfile(CONFIG_FILE), "Building configuration not found.")

    with open(CONFIG_FILE, "r") as f:
        config = yaml.safe_load(f)

    df = pd.read_csv(INPUT_FILE)

    required_columns = {
        "timestamp",
        "sim_time",
        "room_id",
        "temperature",
        "outdoor_temperature",
        "temperature_setpoint",
        "person_count",
        "hvac_schedule_enabled",
        "precooling_active",
        "light_feedback",
        "hvac_command_fraction",
        "hvac_power_w",
        "hvac_cooling_power_kw"
    }

    missing = required_columns - set(df.columns)
    require(not missing, f"Missing input columns: {sorted(missing)}")

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    source = df[
        (df["room_id"] == ZONE) &
        (df["timestamp"] >= START) &
        (df["timestamp"] < END)
    ].copy()

    source = source.sort_values("timestamp").reset_index(drop=True)

    require(
        len(source) == EXPECTED_ROWS,
        f"Expected {EXPECTED_ROWS} source rows, found {len(source)}"
    )

    intervals = source["timestamp"].diff().dropna().dt.total_seconds()

    require(
        (intervals == STEP_SECONDS).all(),
        "Source timestamps are not consecutive 5-minute intervals."
    )

    require(
        source["timestamp"].iloc[0] == START,
        "Incorrect first timestamp."
    )

    require(
        source["timestamp"].iloc[-1] == END - pd.Timedelta(seconds=STEP_SECONDS),
        "Incorrect final timestamp."
    )

    require(
        (source["precooling_active"].astype(int) == 0).all(),
        "Unexpected precooling activity in stress window."
    )

    rooms = {
        room["id"]: room for room in config["rooms"]
    }

    require(ZONE in rooms, f"{ZONE} not found in configuration.")

    room_config = rooms[ZONE]

    baseline = simulate_scenario(
        source, room_config, fault_active=False
    )

    fault = simulate_scenario(
        source, room_config, fault_active=True
    )

    # --------------------------------------------------------
    # VALIDATION
    # --------------------------------------------------------

    require(len(baseline) == EXPECTED_ROWS, "Baseline row count error.")
    require(len(fault) == EXPECTED_ROWS, "Fault row count error.")

    require(
        baseline["timestamp"].equals(fault["timestamp"]),
        "Baseline and F5 timestamps differ."
    )

    require(
        (baseline["internal_heat_gain_kw"] == INTERNAL_HEAT_GAIN_KW).all()
        and (fault["internal_heat_gain_kw"] == INTERNAL_HEAT_GAIN_KW).all(),
        "Thermal stress input is not identical."
    )

    require(
        (fault["actual_cooling_kw"] <=
         room_config["hvac"]["cooling_capacity_kw"] *
         FAULT_CAPACITY_FACTOR + 1e-9).all(),
        "F5 delivered cooling exceeds its capacity limit."
    )

    require(
        (baseline["actual_cooling_kw"] <=
         room_config["hvac"]["cooling_capacity_kw"] + 1e-9).all(),
        "Baseline cooling exceeds nominal capacity."
    )

    require(
        (baseline["cop_actual"] == fault["cop_actual"]).all(),
        "COP differs between scenarios."
    )

    require(
        (baseline["total_power_w"] >= 0).all()
        and (fault["total_power_w"] >= 0).all(),
        "Negative electrical power detected."
    )

    for label, frame in [
        ("Baseline", baseline),
        ("F5", fault)
    ]:
        for column in [
            "hvac_energy_kwh",
            "light_energy_kwh",
            "total_energy_kwh"
        ]:
            require(
                frame[column].diff().dropna().ge(-1e-9).all(),
                f"{label}: decreasing energy counter in {column}"
            )

    requested_above_fault_cap = int(
        (fault["requested_cooling_kw"] >
         room_config["hvac"]["cooling_capacity_kw"] *
         FAULT_CAPACITY_FACTOR + 1e-9).sum()
    )

    temperature_delta = (
        fault["temperature_next"] - baseline["temperature_next"]
    )

    require(
        temperature_delta.iloc[-1] > 0,
        "F5 did not produce the expected thermal degradation."
    )

    # --------------------------------------------------------
    # GROUND TRUTH
    # --------------------------------------------------------

    nominal_capacity_kw = float(
        room_config["hvac"]["cooling_capacity_kw"]
    )

    ground_truth = pd.DataFrame([
        {
            "event_id": "F5_STRESS_001",
            "scenario": "BASELINE",
            "fault_type": "NONE",
            "room_id": ZONE,
            "start_time": START.isoformat(),
            "end_time": END.isoformat(),
            "duration_hours": 6,
            "internal_heat_gain_kw": INTERNAL_HEAT_GAIN_KW,
            "thermal_input_energy_kwh": INTERNAL_HEAT_GAIN_KW * 6,
            "cooling_capacity_nominal_kw": nominal_capacity_kw,
            "cooling_capacity_available_kw": nominal_capacity_kw,
            "cop_nominal": float(room_config["hvac"]["cop_nominal"]),
            "description": "Nominal HVAC capacity under the independent high-load thermal stress test."
        },
        {
            "event_id": "F5_STRESS_001",
            "scenario": "F5_FAULT",
            "fault_type": "F5",
            "room_id": ZONE,
            "start_time": START.isoformat(),
            "end_time": END.isoformat(),
            "duration_hours": 6,
            "internal_heat_gain_kw": INTERNAL_HEAT_GAIN_KW,
            "thermal_input_energy_kwh": INTERNAL_HEAT_GAIN_KW * 6,
            "cooling_capacity_nominal_kw": nominal_capacity_kw,
            "cooling_capacity_available_kw": nominal_capacity_kw * FAULT_CAPACITY_FACTOR,
            "cooling_capacity_factor": FAULT_CAPACITY_FACTOR,
            "cop_nominal": float(room_config["hvac"]["cop_nominal"]),
            "cop_fault": float(room_config["hvac"]["cop_nominal"]),
            "description": "F5: maximum cooling capacity reduced to 50%; nominal COP remains unchanged."
        }
    ])

    # Recheck before writing.
    for path in output_paths:
        require(
            not os.path.exists(path),
            f"Output appeared during generation; refusing to overwrite: {path}"
        )

    baseline.to_csv(BASELINE_FILE, index=False)
    fault.to_csv(FAULT_FILE, index=False)
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False)

    # --------------------------------------------------------
    # REPORT
    # --------------------------------------------------------

    print("\nSOURCE WINDOW: PASS")
    print("Rows per scenario:", EXPECTED_ROWS)
    print("Internal heat gain: 7.5 kW")
    print("Thermal input energy: 45.0 kWh_th")
    print("Duration: 6 hours")

    print("\nBASELINE")
    print("Final temperature at 13:00 UTC:", baseline["temperature_next"].iloc[-1])
    print("Maximum cooling (kW):", baseline["actual_cooling_kw"].max())
    print("HVAC electrical energy (kWh):", baseline["hvac_energy_kwh"].iloc[-1])

    print("\nF5")
    print("Final temperature at 13:00 UTC:", fault["temperature_next"].iloc[-1])
    print("Maximum cooling (kW):", fault["actual_cooling_kw"].max())
    print("HVAC electrical energy (kWh):", fault["hvac_energy_kwh"].iloc[-1])
    print("Requests above 7.5 kW:", requested_above_fault_cap)

    print("\nTHERMAL COMPARISON")
    print("Final temperature difference (C):", round(float(temperature_delta.iloc[-1]), 4))
    print("Maximum temperature difference (C):", round(float(temperature_delta.max()), 4))

    print("\nOUTPUT FILES")
    for path in output_paths:
        print(path)

    print("\nAll structural and physical checks: PASS")


if __name__ == "__main__":
    main()
