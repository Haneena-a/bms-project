from pathlib import Path
import pandas as pd
import yaml

from physics_model import RoomPhysics


# ============================================================
# D3 - Normal weekend meeting scenario
# ============================================================

INPUT_FILE = Path("output/data_normal_42d_RC_precision.csv")
OUTPUT_FILE = Path("output/data_v1_d3.csv")
GROUND_TRUTH_FILE = Path("output/ground_truth_v1_d3.csv")

ROOM_ID = "Z2"
PEOPLE = 12
STEP_SECONDS = 300
MODULATION_BAND_C = 2.0

EVENT_START = pd.Timestamp("2026-01-31 07:00:00", tz="UTC")
EVENT_END = pd.Timestamp("2026-01-31 09:00:00", tz="UTC")

V1_START = pd.Timestamp("2026-01-22 00:00:00", tz="UTC")
V1_END = pd.Timestamp("2026-02-05 00:00:00", tz="UTC")

LOCAL_OFFSET_HOURS = 3


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    # --------------------------------------------------------
    # 1. Prevent accidental overwrite
    # --------------------------------------------------------
    require(INPUT_FILE.exists(), f"Missing input: {INPUT_FILE}")
    require(not OUTPUT_FILE.exists(), f"Output already exists: {OUTPUT_FILE}")
    require(
        not GROUND_TRUTH_FILE.exists(),
        f"Ground truth already exists: {GROUND_TRUTH_FILE}"
    )

    # --------------------------------------------------------
    # 2. Load source and configuration
    # --------------------------------------------------------
    source = pd.read_csv(INPUT_FILE)
    source["timestamp"] = pd.to_datetime(source["timestamp"], utc=True)

    required_columns = {
        "timestamp", "room_id", "temperature",
        "outdoor_temperature", "temperature_setpoint",
        "occupancy", "person_count",
        "hvac_schedule_enabled", "hvac_feedback",
        "hvac_feedback_fraction", "hvac_power_w",
        "hvac_cooling_power_kw", "light_feedback",
        "light_power_w", "light_energy_kwh",
        "hvac_energy_kwh", "total_power_w",
        "total_energy_kwh", "energy_kwh"
    }
    missing = required_columns - set(source.columns)
    require(not missing, f"Missing source columns: {sorted(missing)}")

    with open("building_config.yaml", "r") as file:
        config = yaml.safe_load(file)

    room_matches = [
        room for room in config["rooms"] if room["id"] == ROOM_ID
    ]
    require(len(room_matches) == 1, "Z2 configuration not found uniquely.")
    room_config = room_matches[0]

    # --------------------------------------------------------
    # 3. Extract V1 window
    # --------------------------------------------------------
    v1 = source[
        (source["timestamp"] >= V1_START)
        & (source["timestamp"] < V1_END)
    ].copy()

    v1 = v1.sort_values(["room_id", "timestamp"]).reset_index(drop=True)

    require(len(v1) == 12096, "Unexpected V1 row count.")
    require(
        v1.groupby("room_id").size().to_dict()
        == {"Z1": 4032, "Z2": 4032, "Z3": 4032},
        "Unexpected V1 zone distribution."
    )

    # --------------------------------------------------------
    # 4. Validate D3 source window
    # --------------------------------------------------------
    source_event = v1[
        (v1["room_id"] == ROOM_ID)
        & (v1["timestamp"] >= EVENT_START)
        & (v1["timestamp"] < EVENT_END)
    ].copy()

    require(len(source_event) == 24, "D3 source must contain 24 samples.")
    require(
        (source_event["person_count"] == 0).all(),
        "Source meeting window already contains people."
    )
    require(
        (source_event["hvac_schedule_enabled"] == 0).all(),
        "Source meeting window has an enabled HVAC schedule."
    )
    require(
        (source_event["light_feedback"] == "OFF").all(),
        "Source meeting window already has lighting ON."
    )
    require(
        (source_event["hvac_feedback"] == "OFF").all(),
        "Source meeting window already has HVAC ON."
    )

    # --------------------------------------------------------
    # 5. Prepare Z2 replay from one sample before event
    #    through the end of V1.
    # --------------------------------------------------------
    output = v1.copy()

    zone_global_indices = output.index[
        output["room_id"] == ROOM_ID
    ].to_list()

    zone = output.loc[zone_global_indices].copy().reset_index(drop=True)

    start_positions = zone.index[
        zone["timestamp"] == EVENT_START
    ].to_list()

    require(len(start_positions) == 1, "D3 start timestamp not unique.")
    first_position = start_positions[0]

    require(first_position > 0, "No preceding sample for D3 replay.")
    require(
        zone.loc[first_position - 1, "timestamp"]
        == EVENT_START - pd.Timedelta(seconds=STEP_SECONDS),
        "Previous sample is not exactly five minutes before D3."
    )

    replay_positions = list(range(first_position, len(zone)))
    replay_global_indices = [
        zone_global_indices[position] for position in replay_positions
    ]

    baseline_physics = RoomPhysics(room_config)
    scenario_physics = RoomPhysics(room_config)

    previous_delta = 0.0

    temperatures = []
    people_values = []
    occupancy_values = []
    schedule_values = []
    light_states = []
    hvac_states = []
    hvac_fractions = []
    hvac_powers = []
    cooling_powers = []
    light_powers = []
    event_temperature_deltas = []

    # --------------------------------------------------------
    # 6. Paired baseline/scenario thermal replay
    # --------------------------------------------------------
    for position in replay_positions:
        row = zone.iloc[position]
        timestamp = row["timestamp"]

        in_meeting = EVENT_START <= timestamp < EVENT_END

        outdoor = float(row["outdoor_temperature"])
        setpoint = float(row["temperature_setpoint"])

        original_people = int(row["person_count"])
        original_light_on = row["light_feedback"] == "ON"
        original_hvac_on = row["hvac_feedback"] == "ON"

        original_hvac_fraction = float(
            row["hvac_feedback_fraction"]
        )
        if not original_hvac_on:
            original_hvac_fraction = 0.0

        # Both branches use the same source previous temperature.
        # Scenario also carries its previous counterfactual delta.
        source_previous_temperature = float(
            zone.iloc[position - 1]["temperature"]
        )

        baseline_physics.temperature = source_previous_temperature
        scenario_physics.temperature = (
            source_previous_temperature + previous_delta
        )

        # Baseline replay: preserve original source operation.
        baseline_temperature = baseline_physics.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=original_people,
            hvac_on=original_hvac_on,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=original_hvac_fraction,
            light_on=original_light_on,
        )

        # Scenario inputs: meeting overrides only inside event.
        people = PEOPLE if in_meeting else original_people
        light_on = True if in_meeting else original_light_on

        schedule_enabled = (
            True if in_meeting
            else bool(int(row["hvac_schedule_enabled"]))
        )

        # Use the original proportional controller without ramp limits.
        scenario_fraction = scenario_physics.calculate_hvac_fraction(
            setpoint=setpoint,
            modulation_band_c=MODULATION_BAND_C,
            enabled=schedule_enabled,
        )

        scenario_hvac_on = scenario_fraction > 0.0

        scenario_temperature = scenario_physics.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=people,
            hvac_on=scenario_hvac_on,
            dt_seconds=STEP_SECONDS,
            cooling_fraction=scenario_fraction,
            light_on=light_on,
        )

        scenario_physics.calculate_power(
            hvac_on=scenario_hvac_on,
            light_on=light_on,
            hvac_fraction=scenario_fraction,
        )

        temperature_delta = (
            scenario_temperature - baseline_temperature
        )
        previous_delta = temperature_delta

        if in_meeting:
            event_temperature_deltas.append(temperature_delta)

        temperatures.append(
            round(float(row["temperature"]) + temperature_delta, 3)
        )
        people_values.append(people)
        occupancy_values.append("OCCUPIED" if people > 0 else row["occupancy"])
        schedule_values.append(1 if in_meeting else int(row["hvac_schedule_enabled"]))
        light_states.append("ON" if light_on else "OFF")
        hvac_states.append("ON" if scenario_hvac_on else "OFF")
        hvac_fractions.append(scenario_fraction)
        hvac_powers.append(scenario_physics.hvac_power)
        cooling_powers.append(
            scenario_physics.last_cooling_w / 1000.0
        )
        light_powers.append(scenario_physics.light_power)

    # --------------------------------------------------------
    # 7. Apply replay results to Z2 only
    # --------------------------------------------------------
    output.loc[replay_global_indices, "temperature"] = temperatures
    output.loc[replay_global_indices, "person_count"] = people_values
    output.loc[replay_global_indices, "occupancy"] = occupancy_values

    output.loc[
        replay_global_indices, "hvac_schedule_enabled"
    ] = schedule_values

    output.loc[replay_global_indices, "light_command"] = light_states
    output.loc[replay_global_indices, "light_feedback"] = light_states

    output.loc[replay_global_indices, "hvac_command"] = hvac_states
    output.loc[replay_global_indices, "hvac_feedback"] = hvac_states

    output.loc[
        replay_global_indices, "hvac_command_fraction"
    ] = hvac_fractions
    output.loc[
        replay_global_indices, "hvac_feedback_fraction"
    ] = hvac_fractions

    output.loc[replay_global_indices, "hvac_power_w"] = hvac_powers
    output.loc[
        replay_global_indices, "hvac_cooling_power_kw"
    ] = cooling_powers
    output.loc[replay_global_indices, "light_power_w"] = light_powers

    # --------------------------------------------------------
    # 8. Rebuild cumulative energy counters for replayed Z2
    # --------------------------------------------------------
    previous_source_row = zone.iloc[first_position - 1]

    initial_light_energy = float(
        previous_source_row["light_energy_kwh"]
    )
    initial_hvac_energy = float(
        previous_source_row["hvac_energy_kwh"]
    )
    initial_total_energy = float(
        previous_source_row["total_energy_kwh"]
    )

    energy_step = STEP_SECONDS / 3600000.0

    new_light_power = pd.Series(light_powers, dtype=float)
    new_hvac_power = pd.Series(hvac_powers, dtype=float)
    new_total_power = new_light_power + new_hvac_power

    output.loc[replay_global_indices, "light_energy_kwh"] = (
        initial_light_energy
        + (new_light_power * energy_step).cumsum()
    ).round(5).to_numpy()

    output.loc[replay_global_indices, "hvac_energy_kwh"] = (
        initial_hvac_energy
        + (new_hvac_power * energy_step).cumsum()
    ).round(5).to_numpy()

    new_total_energy = (
        initial_total_energy
        + (new_total_power * energy_step).cumsum()
    ).round(5)

    output.loc[
        replay_global_indices, "total_energy_kwh"
    ] = new_total_energy.to_numpy()

    output.loc[
        replay_global_indices, "energy_kwh"
    ] = new_total_energy.to_numpy()

    output.loc[
        replay_global_indices, "total_power_w"
    ] = new_total_power.round(2).to_numpy()

    # --------------------------------------------------------
    # 9. Independent consistency checks for rebuilt energy counters
    # --------------------------------------------------------
    expected_energy_counters = {
        "light_energy_kwh": (
            initial_light_energy
            + (new_light_power * energy_step).cumsum()
        ).round(5),
        "hvac_energy_kwh": (
            initial_hvac_energy
            + (new_hvac_power * energy_step).cumsum()
        ).round(5),
        "total_energy_kwh": (
            initial_total_energy
            + (new_total_power * energy_step).cumsum()
        ).round(5),
        "energy_kwh": (
            initial_total_energy
            + (new_total_power * energy_step).cumsum()
        ).round(5),
    }

    for column, expected_values in expected_energy_counters.items():
        actual_values = output.loc[
            replay_global_indices, column
        ].astype(float).reset_index(drop=True)

        max_error = (
            actual_values - expected_values.reset_index(drop=True)
        ).abs().max()

        require(
            max_error <= 1e-9,
            f"Energy integration mismatch: {column}, error={max_error}"
        )

    # --------------------------------------------------------
    # 10. D3 event-specific validation
    # --------------------------------------------------------
    event_mask = (
        (output["room_id"] == ROOM_ID)
        & (output["timestamp"] >= EVENT_START)
        & (output["timestamp"] < EVENT_END)
    )
    event = output.loc[event_mask].copy()

    rated_light_power = (
        float(room_config["lighting"]["rated_power_kw"]) * 1000.0
    )

    expected_light_energy = (
        rated_light_power * 2.0 / 1000.0
    )

    require(len(event) == 24, "D3 output must contain 24 samples.")
    require(
        (event["person_count"] == PEOPLE).all(),
        "Incorrect D3 attendee count."
    )
    require(
        (event["occupancy"] == "OCCUPIED").all(),
        "D3 occupancy state mismatch."
    )
    require(
        (event["light_command"] == "ON").all()
        and (event["light_feedback"] == "ON").all(),
        "D3 lighting state mismatch."
    )
    require(
        (event["light_power_w"] == rated_light_power).all(),
        "D3 lighting power is not rated power."
    )
    require(
        (event["hvac_schedule_enabled"] == 1).all(),
        "D3 HVAC schedule override missing."
    )
    require(
        (event["hvac_feedback_fraction"].between(0, 1)).all(),
        "D3 HVAC fraction outside [0,1]."
    )

    post_event_window = output[
        (output["room_id"] == ROOM_ID)
        & (output["timestamp"] >= EVENT_END)
        & (output["timestamp"] <= EVENT_END + pd.Timedelta(minutes=30))
    ].copy()

    source_post_event = zone[
        (zone["timestamp"] >= EVENT_END)
        & (zone["timestamp"] <= EVENT_END + pd.Timedelta(minutes=30))
    ].copy()

    require(
        len(post_event_window) == 7 and len(source_post_event) == 7,
        "Post-meeting recovery window must contain seven samples."
    )

    recovery_columns = [
        "person_count",
        "occupancy",
        "light_command",
        "light_feedback",
        "light_power_w",
        "hvac_schedule_enabled",
    ]

    for column in recovery_columns:
        actual = post_event_window[column].reset_index(drop=True)
        expected = source_post_event[column].reset_index(drop=True)

        require(
            actual.equals(expected),
            f"Post-meeting restoration failed: {column}"
        )

    require(
        (post_event_window["hvac_feedback"] == "OFF").all()
        and (post_event_window["hvac_power_w"] == 0).all(),
        "HVAC did not return to OFF in the immediate recovery window."
    )

    require(
        abs(event["light_power_w"].sum() * energy_step
            - expected_light_energy) < 1e-9,
        "D3 expected lighting energy calculation failed."
    )

    # Energy monotonicity for all zones and counters.
    for room_id, group in output.groupby("room_id"):
        group = group.sort_values("timestamp")
        for column in [
            "light_energy_kwh",
            "hvac_energy_kwh",
            "total_energy_kwh",
            "energy_kwh",
        ]:
            require(
                group[column].diff().dropna().ge(-1e-9).all(),
                f"Energy counter decreased: {room_id}/{column}"
            )

    # Power balance.
    power_error = (
        output["total_power_w"]
        - output["light_power_w"]
        - output["hvac_power_w"]
    ).abs().max()

    require(power_error <= 0.02, "Total power balance check failed.")

    # --------------------------------------------------------
    # 10. Ground truth record
    # --------------------------------------------------------
    local_start = EVENT_START + pd.Timedelta(hours=LOCAL_OFFSET_HOURS)
    local_end = EVENT_END + pd.Timedelta(hours=LOCAL_OFFSET_HOURS)

    event_hvac_energy = (
        event["hvac_power_w"].sum() * energy_step
    )

    require(
        len(event_temperature_deltas) == 24,
        "Temperature-delta history must contain 24 meeting samples."
    )

    event_end_delta = float(event_temperature_deltas[-1])

    ground_truth = pd.DataFrame([{
        "event_id": "D3_V1_Z2_001",
        "event_type": "D3",
        "room_id": ROOM_ID,
        "start_time_utc": EVENT_START.isoformat(),
        "end_time_utc": EVENT_END.isoformat(),
        "start_time_local_utc_plus_3": local_start.isoformat(),
        "end_time_local_utc_plus_3": local_end.isoformat(),
        "duration_minutes": 120,
        "affected_records": 24,
        "attendees": PEOPLE,
        "occupancy": "OCCUPIED",
        "light_command": "ON",
        "light_feedback": "ON",
        "light_power_w": rated_light_power,
        "expected_lighting_energy_kwh": expected_light_energy,
        "hvac_schedule_override": 1,
        "hvac_control": "Original proportional controller",
        "hvac_modulation_band_c": MODULATION_BAND_C,
        "hvac_energy_during_event_kwh": event_hvac_energy,
        "event_end_temperature_delta_c": event_end_delta,
        "description": (
            "Legitimate weekend meeting in Z2 with 12 attendees. "
            "Lighting is ON at rated power. HVAC schedule is manually "
            "enabled for the meeting and uses the original proportional "
            "temperature controller. This is a normal activity scenario, "
            "not an equipment fault."
        )
    }])

    # --------------------------------------------------------
    # 11. Write outputs only after all checks pass
    # --------------------------------------------------------
    output.to_csv(OUTPUT_FILE, index=False, mode="x")
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False, mode="x")

    print("=" * 70)
    print("D3 MEETING GENERATOR: PASS")
    print("=" * 70)
    print("Output rows:", len(output))
    print("Rows per zone:", output.groupby("room_id").size().to_dict())
    print("D3 event records:", len(event))
    print("Attendees:", PEOPLE)
    print("Lighting energy expected (kWh):", expected_light_energy)
    print("HVAC energy during event (kWh):", round(event_hvac_energy, 6))
    print("Event end temperature delta (C):", round(event_end_delta, 6))
    print("Maximum power balance error (W):", power_error)
    print("Output:", OUTPUT_FILE)
    print("Ground truth:", GROUND_TRUTH_FILE)


if __name__ == "__main__":
    main()
