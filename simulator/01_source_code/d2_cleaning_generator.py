import os
import pandas as pd
import yaml

from physics_model import RoomPhysics


INPUT_FILE = "output/data_normal_42d_RC_precision.csv"
OUTPUT_FILE = "output/data_v1_d2.csv"
GROUND_TRUTH_FILE = "output/ground_truth_v1_d2.csv"

STEP_SECONDS = 300
V1_START = pd.Timestamp("2026-01-22T00:00:00Z")
V1_END = pd.Timestamp("2026-02-05T00:00:00Z")

PEOPLE = 3
OCCUPANCY_HEAT_W_PER_PERSON = 100.0
MODULATION_BAND_C = 2.0

CLEANING_SCHEDULE = {
    "Z1": (
        pd.Timestamp("2026-01-26T15:00:00Z"),
        pd.Timestamp("2026-01-26T15:30:00Z"),
    ),
    "Z2": (
        pd.Timestamp("2026-01-26T15:30:00Z"),
        pd.Timestamp("2026-01-26T16:00:00Z"),
    ),
    "Z3": (
        pd.Timestamp("2026-01-26T16:00:00Z"),
        pd.Timestamp("2026-01-26T16:30:00Z"),
    ),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    print("=" * 70)
    print("D2 CLEANING ACTIVITY GENERATOR - CORRECTED")
    print("=" * 70)

    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    require(os.path.isfile(INPUT_FILE), f"Missing input: {INPUT_FILE}")
    require(
        os.path.isfile("building_config.yaml"),
        "Missing building_config.yaml"
    )

    with open("building_config.yaml", "r") as f:
        config = yaml.safe_load(f)

    source = pd.read_csv(INPUT_FILE)
    source["timestamp"] = pd.to_datetime(
        source["timestamp"], utc=True
    )

    required = {
        "timestamp", "sim_time", "room_id",
        "temperature", "outdoor_temperature",
        "temperature_setpoint", "person_count", "occupancy",
        "hvac_schedule_enabled",
        "light_command", "light_feedback", "light_power_w",
        "hvac_command", "hvac_feedback",
        "hvac_command_fraction", "hvac_feedback_fraction",
        "hvac_power_w", "hvac_cooling_power_kw",
        "light_energy_kwh", "hvac_energy_kwh",
        "total_power_w", "total_energy_kwh", "energy_kwh",
    }

    require(
        required.issubset(source.columns),
        f"Missing columns: {sorted(required - set(source.columns))}"
    )
    require(len(source) == 36288, "Source must contain 36288 rows.")
    require(
        set(source["room_id"].unique()) == {"Z1", "Z2", "Z3"},
        "Unexpected room identifiers."
    )

    source = source.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    room_configs = {
        room["id"]: room for room in config["rooms"]
    }
    require(
        set(room_configs) == {"Z1", "Z2", "Z3"},
        "Building configuration zones do not match source."
    )

    # Validate the time series and source event windows.
    for room_id in ("Z1", "Z2", "Z3"):
        zone = source[
            source["room_id"] == room_id
        ].sort_values("sim_time").reset_index(drop=True)

        require(len(zone) == 12096, f"{room_id}: incorrect source row count.")
        require(
            zone["timestamp"].is_unique,
            f"{room_id}: duplicate timestamps."
        )
        require(
            (zone["timestamp"].diff().dropna()
             == pd.Timedelta(seconds=STEP_SECONDS)).all(),
            f"{room_id}: timestamps are not spaced at 5 minutes."
        )

        start, end = CLEANING_SCHEDULE[room_id]
        event = zone[
            (zone["timestamp"] >= start) &
            (zone["timestamp"] < end)
        ]

        require(len(event) == 6, f"{room_id}: expected six source samples.")
        require(
            (event["person_count"] == 0).all(),
            f"{room_id}: source is not unoccupied before D2."
        )
        require(
            (event["light_feedback"] == "OFF").all(),
            f"{room_id}: source lighting must be OFF before D2."
        )
        require(
            (event["hvac_feedback"] == "OFF").all(),
            f"{room_id}: source HVAC must be OFF during D2."
        )
        require(
            (pd.to_numeric(event["hvac_schedule_enabled"]) == 0).all(),
            f"{room_id}: HVAC schedule must be disabled during D2."
        )

    processed_zones = []
    ground_truth_rows = []
    thermal_event_deltas = {}

    # Each zone starts its replay at its own cleaning start.
    for room_id in ("Z1", "Z2", "Z3"):
        print(f"\nProcessing {room_id}...")

        room_config = room_configs[room_id]
        source_zone = (
            source[source["room_id"] == room_id]
            .sort_values("sim_time")
            .reset_index(drop=True)
            .copy()
        )
        output_zone = source_zone.copy()

        event_start, event_end = CLEANING_SCHEDULE[room_id]

        start_positions = source_zone.index[
            source_zone["timestamp"] >= event_start
        ].tolist()

        require(start_positions, f"{room_id}: no replay samples.")
        first_position = start_positions[0]

        require(
            first_position > 0,
            f"{room_id}: missing pre-event sample."
        )

        previous_row = source_zone.iloc[first_position - 1]
        require(
            previous_row["timestamp"]
            == event_start - pd.Timedelta(seconds=STEP_SECONDS),
            f"{room_id}: missing the sample immediately before event."
        )

        baseline_physics = RoomPhysics(room_config)
        scenario_physics = RoomPhysics(room_config)

        # The previous source temperature is the initial state.
        previous_delta = 0.0

        replay_positions = list(
            range(first_position, len(source_zone))
        )

        scenario_temperature = []
        scenario_hvac_fraction = []
        scenario_hvac_power = []
        scenario_cooling_kw = []
        scenario_light_power = []
        scenario_people = []
        scenario_occupancy = []
        scenario_light_state = []
        event_temperature_deltas = []

        for position in replay_positions:
            row = source_zone.iloc[position]
            timestamp = row["timestamp"]

            is_cleaning = event_start <= timestamp < event_end

            original_people = int(row["person_count"])
            original_light_on = row["light_feedback"] == "ON"
            original_hvac_on = row["hvac_feedback"] == "ON"

            outdoor = float(row["outdoor_temperature"])
            setpoint = float(row["temperature_setpoint"])
            schedule_enabled = bool(
                int(row["hvac_schedule_enabled"])
            )

            original_hvac_fraction = float(
                row["hvac_feedback_fraction"]
            )
            if not original_hvac_on:
                original_hvac_fraction = 0.0

            # Paired one-step replay:
            # reset baseline to the original preceding CSV temperature.
            # Start scenario from that same temperature plus the
            # counterfactual temperature difference from the prior step.
            source_previous_temperature = float(
                source_zone.iloc[position - 1]["temperature"]
            )

            baseline_physics.temperature = source_previous_temperature
            scenario_physics.temperature = (
                source_previous_temperature + previous_delta
            )

            baseline_temperature = baseline_physics.update_temperature(
                outdoor_temperature=outdoor,
                occupancy=original_people,
                hvac_on=original_hvac_on,
                dt_seconds=STEP_SECONDS,
                cooling_fraction=original_hvac_fraction,
                light_on=original_light_on,
            )

            people = PEOPLE if is_cleaning else original_people
            light_on = True if is_cleaning else original_light_on

            scenario_fraction = (
                scenario_physics.calculate_hvac_fraction(
                    setpoint=setpoint,
                    modulation_band_c=MODULATION_BAND_C,
                    enabled=schedule_enabled,
                )
            )

            scenario_hvac_on = scenario_fraction > 0.0

            scenario_temperature_now = (
                scenario_physics.update_temperature(
                    outdoor_temperature=outdoor,
                    occupancy=people,
                    hvac_on=scenario_hvac_on,
                    dt_seconds=STEP_SECONDS,
                    cooling_fraction=scenario_fraction,
                    light_on=light_on,
                )
            )

            scenario_physics.calculate_power(
                hvac_on=scenario_hvac_on,
                light_on=light_on,
                hvac_fraction=scenario_fraction,
            )

            temperature_delta = (
                scenario_temperature_now - baseline_temperature
            )
            previous_delta = temperature_delta

            # Apply only the difference to the original source temperature.
            scenario_temperature.append(
                round(
                    float(row["temperature"]) + temperature_delta,
                    3,
                )
            )

            scenario_hvac_fraction.append(scenario_fraction)
            scenario_hvac_power.append(scenario_physics.hvac_power)
            scenario_cooling_kw.append(
                scenario_physics.last_cooling_w / 1000.0
            )
            scenario_light_power.append(scenario_physics.light_power)
            scenario_people.append(people)
            scenario_occupancy.append(
                "OCCUPIED" if people > 0 else "UNOCCUPIED"
            )
            scenario_light_state.append("ON" if light_on else "OFF")

            if is_cleaning:
                event_temperature_deltas.append(temperature_delta)

        # Apply the scenario outputs to this zone only.
        replay = replay_positions

        output_zone.loc[replay, "temperature"] = scenario_temperature
        output_zone.loc[replay, "person_count"] = scenario_people
        output_zone.loc[replay, "occupancy"] = scenario_occupancy

        output_zone.loc[replay, "light_command"] = scenario_light_state
        output_zone.loc[replay, "light_feedback"] = scenario_light_state
        output_zone.loc[replay, "light_power_w"] = [
            round(value, 2) for value in scenario_light_power
        ]

        output_zone.loc[replay, "hvac_command_fraction"] = (
            scenario_hvac_fraction
        )
        output_zone.loc[replay, "hvac_feedback_fraction"] = (
            scenario_hvac_fraction
        )
        output_zone.loc[replay, "hvac_command"] = [
            "ON" if value > 0.0 else "OFF"
            for value in scenario_hvac_fraction
        ]
        output_zone.loc[replay, "hvac_feedback"] = [
            "ON" if value > 0.0 else "OFF"
            for value in scenario_hvac_fraction
        ]
        output_zone.loc[replay, "hvac_power_w"] = [
            round(value, 2) for value in scenario_hvac_power
        ]
        output_zone.loc[replay, "hvac_cooling_power_kw"] = [
            round(value, 3) for value in scenario_cooling_kw
        ]

        # Rebuild cumulative energy from the last untouched source sample.
        # This avoids negative increments caused by adding rounded deltas
        # to independently rounded source counters.
        new_light_power = output_zone.loc[
            replay, "light_power_w"
        ].to_numpy(dtype=float)

        new_hvac_power = output_zone.loc[
            replay, "hvac_power_w"
        ].to_numpy(dtype=float)

        new_total_power = new_light_power + new_hvac_power

        initial_light_energy = float(
            source_zone.loc[first_position - 1, "light_energy_kwh"]
        )
        initial_hvac_energy = float(
            source_zone.loc[first_position - 1, "hvac_energy_kwh"]
        )
        initial_total_energy = float(
            source_zone.loc[first_position - 1, "total_energy_kwh"]
        )

        energy_step = STEP_SECONDS / 3600000.0

        output_zone.loc[replay, "light_energy_kwh"] = (
            initial_light_energy
            + (new_light_power * energy_step).cumsum()
        ).round(5)

        output_zone.loc[replay, "hvac_energy_kwh"] = (
            initial_hvac_energy
            + (new_hvac_power * energy_step).cumsum()
        ).round(5)

        new_total_energy = (
            initial_total_energy
            + (new_total_power * energy_step).cumsum()
        ).round(5)

        output_zone.loc[replay, "total_energy_kwh"] = new_total_energy
        output_zone.loc[replay, "energy_kwh"] = new_total_energy

        output_zone.loc[replay, "total_power_w"] = (
            new_total_power
        ).round(2)

        # Event-specific validation.
        event_mask = (
            (output_zone["timestamp"] >= event_start)
            & (output_zone["timestamp"] < event_end)
        )
        event = output_zone.loc[event_mask]

        rated_light_power = (
            float(room_config["lighting"]["rated_power_kw"]) * 1000.0
        )
        expected_light_energy = rated_light_power * 0.5 / 1000.0

        require(len(event) == 6, f"{room_id}: expected six output samples.")
        require(
            (event["person_count"] == PEOPLE).all(),
            f"{room_id}: incorrect cleaning team size."
        )
        require(
            (event["occupancy"] == "OCCUPIED").all(),
            f"{room_id}: occupancy state mismatch."
        )
        require(
            (event["light_command"] == "ON").all()
            and (event["light_feedback"] == "ON").all(),
            f"{room_id}: lighting must be ON during cleaning."
        )
        require(
            (event["light_power_w"] - rated_light_power).abs().max() < 0.01,
            f"{room_id}: incorrect lighting power."
        )
        require(
            (event["hvac_feedback"] == "OFF").all()
            and (event["hvac_power_w"] == 0).all()
            and (event["hvac_cooling_power_kw"] == 0).all(),
            f"{room_id}: HVAC must remain OFF during cleaning."
        )

        actual_event_light_energy = (
            event["light_power_w"].sum()
            * STEP_SECONDS / 3600000.0
        )
        require(
            abs(actual_event_light_energy - expected_light_energy) < 1e-9,
            f"{room_id}: event lighting energy mismatch."
        )

        # A three-person team must cause a positive, plausible
        # thermal difference under the configured RC model.
        final_event_delta = event_temperature_deltas[-1]
        require(
            0.02 < final_event_delta < 0.20,
            f"{room_id}: unexpected event-end thermal delta "
            f"({final_event_delta:.5f} C)."
        )
        thermal_event_deltas[room_id] = final_event_delta

        # All rows before this zone's own event must remain identical.
        unchanged_mask = (
            source_zone["timestamp"] < event_start
        )
        pd.testing.assert_frame_equal(
            output_zone.loc[unchanged_mask].reset_index(drop=True),
            source_zone.loc[unchanged_mask].reset_index(drop=True),
            check_dtype=False,
        )

        # Ground truth uses UTC and local UTC+3 timestamps.
        local_start = event_start.tz_convert("Etc/GMT-3")
        local_end = event_end.tz_convert("Etc/GMT-3")

        ground_truth_rows.append({
            "event_id": f"D2_V1_{room_id}_001",
            "event_type": "D2",
            "room_id": room_id,
            "start_time_utc": event_start.isoformat(),
            "end_time_utc": event_end.isoformat(),
            "start_time_local_utc_plus_3": local_start.isoformat(),
            "end_time_local_utc_plus_3": local_end.isoformat(),
            "duration_minutes": 30,
            "affected_records": 6,
            "person_count": PEOPLE,
            "occupancy": "OCCUPIED",
            "light_command": "ON",
            "light_feedback": "ON",
            "light_power_w": rated_light_power,
            "expected_lighting_energy_kwh": expected_light_energy,
            "hvac_during_event": "OFF",
            "occupancy_heat_w": PEOPLE * OCCUPANCY_HEAT_W_PER_PERSON,
            "event_end_temperature_delta_c": final_event_delta,
            "description": (
                "Normal cleaning activity by a three-person team "
                "moving sequentially between zones. "
                "This is not an equipment fault."
            ),
        })

        processed_zones.append(output_zone)

        print(
            f"{room_id}: 6 records; "
            f"lighting energy={expected_light_energy:.3f} kWh; "
            f"event-end temperature delta={final_event_delta:.4f} C"
        )

    # Assemble the complete scenario, then extract the official V1 period.
    generated = pd.concat(
        processed_zones, ignore_index=True
    ).sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    require(len(generated) == 36288, "Generated dataset row count mismatch.")

    v1 = generated[
        (generated["timestamp"] >= V1_START)
        & (generated["timestamp"] < V1_END)
    ].copy()

    v1 = v1.sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    require(len(v1) == 12096, "V1 must contain 12096 rows.")

    for room_id in ("Z1", "Z2", "Z3"):
        zone_v1 = v1[v1["room_id"] == room_id]
        require(
            len(zone_v1) == 4032,
            f"{room_id}: V1 row count mismatch."
        )

    # Exactly six affected samples per zone, eighteen in total.
    total_affected = 0
    for room_id, (start, end) in CLEANING_SCHEDULE.items():
        event = v1[
            (v1["room_id"] == room_id)
            & (v1["timestamp"] >= start)
            & (v1["timestamp"] < end)
        ]
        require(len(event) == 6, f"{room_id}: V1 event count mismatch.")
        total_affected += len(event)

    require(total_affected == 18, "D2 must affect exactly 18 records.")

    # During the 90-minute window, only one zone is occupied at a time.
    overall_window = v1[
        (v1["timestamp"] >= min(x[0] for x in CLEANING_SCHEDULE.values()))
        & (v1["timestamp"] < max(x[1] for x in CLEANING_SCHEDULE.values()))
    ]

    for timestamp, group in overall_window.groupby("timestamp"):
        occupied = group[group["person_count"] > 0]
        require(
            len(occupied) <= 1,
            f"More than one zone is occupied by the cleaning team at {timestamp}."
        )

    # Total lighting energy added by D2 must equal 5.75 kWh.
    ground_truth = pd.DataFrame(ground_truth_rows)
    total_expected_lighting = ground_truth[
        "expected_lighting_energy_kwh"
    ].sum()

    require(
        abs(total_expected_lighting - 5.75) < 1e-9,
        "Expected D2 lighting energy must total 5.75 kWh."
    )

    # Power balance and cumulative energy monotonicity.
    power_error = (
        v1["total_power_w"]
        - v1["light_power_w"]
        - v1["hvac_power_w"]
    ).abs().max()

    require(power_error < 0.02, "Total electrical power balance failed.")

    for room_id in ("Z1", "Z2", "Z3"):
        zone_v1 = v1[
            v1["room_id"] == room_id
        ].sort_values("sim_time")

        for column in (
            "light_energy_kwh",
            "hvac_energy_kwh",
            "total_energy_kwh",
        ):
            require(
                (zone_v1[column].diff().dropna() >= -1e-8).all(),
                f"{room_id}: {column} is not monotonic."
            )

    # Confirm all rows before the first event remain exactly unchanged.
    original_v1 = source[
        (source["timestamp"] >= V1_START)
        & (source["timestamp"] < V1_END)
    ].sort_values(
        ["sim_time", "room_id"]
    ).reset_index(drop=True)

    generated_pre_event = v1[
        v1["timestamp"] < min(x[0] for x in CLEANING_SCHEDULE.values())
    ].reset_index(drop=True)

    original_pre_event = original_v1[
        original_v1["timestamp"] < min(x[0] for x in CLEANING_SCHEDULE.values())
    ].reset_index(drop=True)

    pd.testing.assert_frame_equal(
        generated_pre_event,
        original_pre_event,
        check_dtype=False,
    )

    # Recheck paths before creating outputs.
    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} appeared during generation. No overwrite."
            )

    v1.to_csv(OUTPUT_FILE, index=False, mode="x")
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False, mode="x")

    print("\n" + "=" * 70)
    print("D2 GENERATION COMPLETED")
    print("=" * 70)
    print("V1 rows:", len(v1))
    print("Rows per zone: 4032")
    print("Affected rows:", total_affected)
    print("Ground truth events:", len(ground_truth))
    print("Additional lighting energy:", f"{total_expected_lighting:.3f} kWh")
    print("Thermal event-end deltas:", thermal_event_deltas)
    print("Maximum power balance error:", power_error)
    print("Pre-event source preservation: PASS")
    print("HVAC OFF during cleaning: PASS")
    print("Energy monotonicity: PASS")
    print("D2 GENERATOR: PASS")


if __name__ == "__main__":
    main()
