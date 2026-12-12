
import csv
import yaml
import math
import os

from datetime import datetime, timedelta, timezone
from physics_model import RoomPhysics


def main():
    # -------------------------------------------------
    # 1. Load and validate configuration
    # -------------------------------------------------
    with open("building_config.yaml", "r") as f:
        config = yaml.safe_load(f)

    duration_days = config["simulation"]["duration_days"]
    step_seconds = config["building"]["simulation_step_seconds"]
    expected_samples = config["simulation"]["samples_per_zone"]

    offset_hours = config["schedule"]["timezone_offset_hours"]
    local_timezone = timezone(timedelta(hours=offset_hours))

    workdays = set(config["schedule"]["workdays"])
    start_hour = config["schedule"]["start_hour"]
    end_hour = config["schedule"]["end_hour"]

    setpoint_default = 24.0
    precooling_minutes = 45
    modulation_band_c = 2.0

    if step_seconds != 300:
        raise ValueError("Simulation step must be 300 seconds.")

    total_steps = duration_days * 86400 // step_seconds

    if total_steps != expected_samples:
        raise ValueError(
            f"Expected {expected_samples} samples per zone, "
            f"but configuration produces {total_steps}."
        )

    # -------------------------------------------------
    # 2. Initialize room physics models
    # -------------------------------------------------
    rooms = {}

    for room_config in config["rooms"]:
        rooms[room_config["id"]] = {
            "physics": RoomPhysics(room_config),
            "config": room_config
        }

    # -------------------------------------------------
    # 3. Output configuration
    # -------------------------------------------------
    output_file = "output/data_normal_42d_RC_precision.csv"
    os.makedirs("output", exist_ok=True)

    # Never overwrite an existing dataset.
    if os.path.exists(output_file):
        raise FileExistsError(
            f"{output_file} already exists. "
            "Rename or back it up before generating new data."
        )

    fieldnames = [
        "sim_time",
        "timestamp",
        "local_timestamp",
        "building_id",
        "room_id",
        "temperature",
        "outdoor_temperature",
        "temperature_setpoint",
        "occupancy",
        "person_count",
        "precooling_active",
        "hvac_schedule_enabled",
        "light_command",
        "light_feedback",
        "light_power_w",
        "light_energy_kwh",
        "hvac_command",
        "hvac_feedback",
        "hvac_command_fraction",
        "hvac_feedback_fraction",
        "hvac_power_w",
        "hvac_cooling_power_kw",
        "hvac_energy_kwh",
        "total_power_w",
        "total_energy_kwh",
        "energy_kwh",
        "smoke_level"
    ]

    # -------------------------------------------------
    # 4. Separate cumulative energy counters
    # -------------------------------------------------
    energy = {}

    for room_id in rooms:
        energy[room_id] = {
            "light": 0.0,
            "hvac": 0.0,
            "total": 0.0
        }

    # -------------------------------------------------
    # 5. Simulation time
    # -------------------------------------------------
    start_time = datetime(2026, 1, 1, tzinfo=timezone.utc)

    start_minute = start_hour * 60
    end_minute = end_hour * 60
    precooling_start_minute = start_minute - precooling_minutes

    # -------------------------------------------------
    # 6. Generate normal-operation dataset
    # -------------------------------------------------
    total_records = 0

    with open(output_file, "x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for step in range(total_steps):
            current_time = start_time + timedelta(
                seconds=step * step_seconds
            )

            local_time = current_time.astimezone(local_timezone)

            local_day = local_time.strftime("%A")
            minute_of_day = local_time.hour * 60 + local_time.minute

            is_workday = local_day in workdays

            working_hours = (
                is_workday
                and start_minute <= minute_of_day < end_minute
            )

            precooling_active = (
                is_workday
                and precooling_start_minute <= minute_of_day < start_minute
            )

            hvac_schedule_enabled = (
                working_hours or precooling_active
            )

            # Outdoor temperature: daily sinusoidal profile.
            decimal_hour = (
                local_time.hour + local_time.minute / 60.0
            )

            outdoor = (
                config["environment"]["outdoor_temperature"]
                + 5.0 * math.sin(
                    2 * math.pi * (decimal_hour - 8) / 24
                )
            )

            # -------------------------------------------------
            # 7. Process each zone
            # -------------------------------------------------
            for room_id, room_data in rooms.items():

                physics = room_data["physics"]
                room_config = room_data["config"]

                setpoint = room_config["hvac"].get(
                    "temperature_setpoint",
                    setpoint_default
                )

                # Synthetic occupancy: 25% of maximum during work.
                if working_hours:
                    person_count = max(
                        1,
                        round(room_config["max_occupancy"] * 0.25)
                    )
                else:
                    person_count = 0

                occupancy = (
                    "OCCUPIED"
                    if person_count > 0
                    else "UNOCCUPIED"
                )

                # -------------------------------------------------
                # 8. Lighting command and feedback
                # -------------------------------------------------
                light_command = working_hours and person_count > 0

                # Normal operation: feedback follows command.
                light_feedback = light_command

                # -------------------------------------------------
                # 9. Proportional HVAC controller
                # -------------------------------------------------
                hvac_command_fraction = physics.calculate_hvac_fraction(
                    setpoint=setpoint,
                    modulation_band_c=modulation_band_c,
                    enabled=hvac_schedule_enabled
                )

                hvac_command = hvac_command_fraction > 0.0

                # Normal operation: equipment follows command.
                hvac_feedback = hvac_command
                hvac_feedback_fraction = hvac_command_fraction

                # -------------------------------------------------
                # 10. Update thermal model
                # -------------------------------------------------
                temperature = physics.update_temperature(
                    outdoor_temperature=outdoor,
                    occupancy=person_count,
                    hvac_on=hvac_feedback,
                    dt_seconds=step_seconds,
                    cooling_fraction=hvac_feedback_fraction
                )

                # -------------------------------------------------
                # 11. Calculate electrical power
                # -------------------------------------------------
                total_power = physics.calculate_power(
                    hvac_on=hvac_feedback,
                    light_on=light_feedback,
                    hvac_fraction=hvac_feedback_fraction
                )

                hvac_power = physics.hvac_power
                light_power = physics.light_power

                hvac_cooling_power_kw = (
                    physics.last_cooling_w / 1000.0
                )

                # -------------------------------------------------
                # 12. Calculate separate energy consumption
                # -------------------------------------------------
                energy[room_id]["light"] += (
                    light_power * step_seconds / 3600000
                )

                energy[room_id]["hvac"] += (
                    hvac_power * step_seconds / 3600000
                )

                energy[room_id]["total"] += (
                    total_power * step_seconds / 3600000
                )

                # -------------------------------------------------
                # 13. Write record
                # -------------------------------------------------
                writer.writerow({
                    "sim_time": int(current_time.timestamp()),
                    "timestamp": current_time.isoformat(),
                    "local_timestamp": local_time.isoformat(),

                    "building_id": config["building"]["id"],
                    "room_id": room_id,

                    "temperature": round(temperature, 3),
                    "outdoor_temperature": round(outdoor, 3),
                    "temperature_setpoint": setpoint,

                    "occupancy": occupancy,
                    "person_count": person_count,

                    "precooling_active": int(precooling_active),
                    "hvac_schedule_enabled": int(
                        hvac_schedule_enabled
                    ),

                    "light_command": (
                        "ON" if light_command else "OFF"
                    ),
                    "light_feedback": (
                        "ON" if light_feedback else "OFF"
                    ),
                    "light_power_w": round(light_power, 2),
                    "light_energy_kwh": round(
                        energy[room_id]["light"], 5
                    ),

                    "hvac_command": (
                        "ON" if hvac_command else "OFF"
                    ),
                    "hvac_feedback": (
                        "ON" if hvac_feedback else "OFF"
                    ),
                    "hvac_command_fraction": hvac_command_fraction,
                    "hvac_feedback_fraction": hvac_feedback_fraction,
                    "hvac_power_w": round(hvac_power, 2),
                    "hvac_cooling_power_kw": round(
                        hvac_cooling_power_kw, 3
                    ),
                    "hvac_energy_kwh": round(
                        energy[room_id]["hvac"], 5
                    ),

                    "total_power_w": round(total_power, 2),
                    "total_energy_kwh": round(
                        energy[room_id]["total"], 5
                    ),
                    "energy_kwh": round(
                        energy[room_id]["total"], 5
                    ),

                    "smoke_level": 0.0
                })

                total_records += 1

    # -------------------------------------------------
    # 14. Final report
    # -------------------------------------------------
    expected_total = expected_samples * len(rooms)

    print("\nSIMULATION COMPLETED")
    print("=" * 50)
    print("Duration:", duration_days, "days")
    print("Step:", step_seconds, "seconds")
    print("Zones:", len(rooms))
    print("Samples per zone:", expected_samples)
    print("Expected total records:", expected_total)
    print("Actual total records:", total_records)
    print("Output:", output_file)

    if total_records != expected_total:
        raise RuntimeError("Record count validation FAILED.")

    print("RECORD COUNT VALIDATION: PASS")
    print("SIMULATION ENGINE: READY")


if __name__ == "__main__":
    main()

