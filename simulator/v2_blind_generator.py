#!/usr/bin/env python3
"""
M11 - V2 blind dataset generator.

The approved event schedule is fixed and recorded in ground truth.
SEED is reproducibility metadata; it is NOT used to select event locations.

The generator:
- Reads the untouched 42-day natural dataset.
- Replays affected thermal zones from the beginning of the simulation.
- Combines sequential faults in each zone within one replay.
- Extracts the final blind-test window only.
- Refuses to overwrite existing V2 outputs.
- Does not implement or tune detection thresholds.
"""

from pathlib import Path
from datetime import datetime, timezone
import hashlib
import sys

import numpy as np
import pandas as pd
import yaml

from physics_model import RoomPhysics


ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "output" / "data_normal_42d_RC_precision.csv"
CONFIG = ROOT / "building_config.yaml"

OUTPUT_DATA = ROOT / "output" / "data_v2.csv"
OUTPUT_GT = ROOT / "output" / "ground_truth_v2.csv"

SEED = 20261212
DT_SECONDS = 300
DT_HOURS = DT_SECONDS / 3600.0

V2_START = pd.Timestamp("2026-02-05 00:00:00", tz="UTC")
V2_END = pd.Timestamp("2026-02-12 00:00:00", tz="UTC")

SCHEDULE_MODE = "preapproved_three_event_schedule_seed_recorded_not_used_for_event_selection"

EVENTS = [
    {
        "event_id": "F1_V2_001",
        "fault_type": "F1",
        "room_id": "Z2",
        "start": "2026-02-11 14:00:00",
        "end": "2026-02-11 17:00:00",
        "description": "Lighting remains ON after working hours",
    },
    {
        "event_id": "F4_V2_001",
        "fault_type": "F4",
        "room_id": "Z3",
        "start": "2026-02-08 04:00:00",
        "end": "2026-02-09 04:00:00",
        "description": "COP reduced to 60 percent of nominal",
    },
    {
        "event_id": "F6_V2_001",
        "fault_type": "F6",
        "room_id": "Z2",
        "start": "2026-02-08 02:25:00",
        "end": "2026-02-08 04:25:00",
        "description": "Temperature sensor reading frozen",
    },
]

V1_FAULT_ZONES = {
    "F1": "Z1",
    "F2": "Z1",
    "F3": "Z3",
    "F4": "Z2",
    "F5": "Z3",
    "F6": "Z1",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def utc(value):
    return pd.Timestamp(value, tz="UTC")


def validate_inputs(df, config):
    required = {
        "timestamp", "room_id", "temperature", "outdoor_temperature",
        "temperature_setpoint", "occupancy", "person_count",
        "precooling_active", "hvac_schedule_enabled",
        "light_command", "light_feedback", "light_power_w",
        "light_energy_kwh", "hvac_command", "hvac_feedback",
        "hvac_command_fraction", "hvac_feedback_fraction",
        "hvac_power_w", "hvac_cooling_power_kw",
        "hvac_energy_kwh", "total_power_w",
        "total_energy_kwh", "energy_kwh", "smoke_level",
    }

    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing input columns: {sorted(missing)}")

    if len(df) != 36288:
        raise ValueError(f"Expected 36288 source rows, found {len(df)}")

    counts = df.groupby("room_id").size().to_dict()
    if counts != {"Z1": 12096, "Z2": 12096, "Z3": 12096}:
        raise ValueError(f"Unexpected source zone counts: {counts}")

    if df.duplicated(["room_id", "timestamp"]).any():
        raise ValueError("Duplicate room/timestamp records in source")

    times = pd.to_datetime(df["timestamp"], utc=True)
    for room_id, group in df.assign(_time=times).groupby("room_id"):
        ordered = group["_time"].sort_values()
        differences = ordered.diff().dropna().dt.total_seconds()
        if not (differences == DT_SECONDS).all():
            raise ValueError(f"Non-5-minute time step detected in {room_id}")

    if config["building"]["simulation_step_seconds"] != DT_SECONDS:
        raise ValueError("Config time step does not match 300 seconds")


def event_mask(times, event):
    start = utc(event["start"])
    end = utc(event["end"])
    return (times >= start) & (times < end)


def make_event_lookup():
    lookup = {}
    for event in EVENTS:
        lookup[event["fault_type"]] = {
            **event,
            "start_utc": utc(event["start"]),
            "end_utc": utc(event["end"]),
        }
    return lookup


def replay_thermal_zone(source_zone, room_config, relevant_events):
    """
    Replay one complete zone from the beginning of the natural simulation.

    Baseline physics follows the original HVAC feedback fractions.
    Fault physics follows the injected fault and its own thermal state.
    Output temperature is the original source temperature plus the
    counterfactual thermal difference, preserving the original baseline.
    """

    baseline = RoomPhysics(room_config)
    faulty = RoomPhysics(room_config)

    records = source_zone.copy().reset_index(drop=True)
    times = pd.to_datetime(records["timestamp"], utc=True)

    first_fault_start = min(e["start_utc"] for e in relevant_events)

    temperature_delta = []
    hvac_commands = []
    hvac_feedbacks = []
    hvac_command_fractions = []
    hvac_feedback_fractions = []
    hvac_powers = []
    cooling_powers = []
    light_powers = []
    light_commands = []
    light_feedbacks = []

    energy_light = 0.0
    energy_hvac = 0.0
    energy_total = 0.0
    light_energies = []
    hvac_energies = []
    total_energies = []

    for i, row in records.iterrows():
        now = times.iloc[i]

        occupancy = float(row["person_count"])
        outdoor = float(row["outdoor_temperature"])
        setpoint = float(row["temperature_setpoint"])
        schedule_enabled = bool(row["hvac_schedule_enabled"])
        source_hvac_on = str(row["hvac_feedback"]).strip().upper() == "ON"
        source_fraction = float(row["hvac_feedback_fraction"])
        source_light_on = str(row["light_feedback"]).strip().upper() == "ON"

        active_faults = [
            e for e in relevant_events
            if e["start_utc"] <= now < e["end_utc"]
        ]
        active_types = {e["fault_type"] for e in active_faults}

        # Baseline branch: reproduce the original, fault-free HVAC behavior.
        baseline_hvac_on = source_hvac_on
        baseline_fraction = max(0.0, min(1.0, source_fraction))

        baseline.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=occupancy,
            hvac_on=baseline_hvac_on,
            dt_seconds=DT_SECONDS,
            cooling_fraction=baseline_fraction,
            cooling_capacity_factor=1.0,
            light_on=source_light_on,
        )

        # Fault branch: before the first fault, follow the original baseline.
        if now < first_fault_start:
            requested_fraction = max(0.0, min(1.0, source_fraction))
            hvac_on = source_hvac_on
        else:
            requested_fraction = faulty.calculate_hvac_fraction(
                setpoint,
                enabled=schedule_enabled,
            )
            hvac_on = requested_fraction > 0.0

        # F3: HVAC runs without occupancy at the approved fixed fraction.
        if "F3" in active_types:
            requested_fraction = 0.21
            hvac_on = True

        # F2: command OFF, but lighting feedback and physical power remain ON.
        light_command = str(row["light_command"]).strip().upper() == "ON"
        light_feedback = source_light_on

        if "F2" in active_types:
            light_command = False
            light_feedback = True

        # F4: degraded COP. F5: reduced maximum cooling capacity.
        cop_factor = 0.60 if "F4" in active_types else 1.0

        (
            electrical_fraction,
            delivered_fraction,
            actual_cop,
        ) = faulty.calculate_hvac_performance(
            requested_fraction,
            cop_factor=cop_factor,
        )

        electrical_fraction = float(electrical_fraction)
        delivered_fraction = float(delivered_fraction)
        actual_cop = float(actual_cop)

        if "F5" in active_types:
            nominal_capacity = float(room_config["hvac"]["cooling_capacity_kw"])
            available_capacity = nominal_capacity * 0.50
            requested_cooling_kw = nominal_capacity * requested_fraction
            delivered_cooling_kw = min(requested_cooling_kw, available_capacity)

            delivered_fraction = (
                delivered_cooling_kw / nominal_capacity
                if nominal_capacity > 0 else 0.0
            )
            electrical_fraction = delivered_cooling_kw / actual_cop / (
                float(room_config["hvac"]["rated_power_kw"])
            )

            electrical_fraction = max(0.0, min(1.0, electrical_fraction))
            delivered_fraction = max(0.0, min(1.0, delivered_fraction))

        else:
            delivered_cooling_kw = (
                float(room_config["hvac"]["cooling_capacity_kw"]) * delivered_fraction
            )

        if "F3" in active_types:
            # F3 is a normal-COP operating fault, not a COP degradation.
            delivered_fraction = requested_fraction
            electrical_fraction = requested_fraction
            actual_cop = float(room_config["hvac"]["cop_nominal"])
            delivered_cooling_kw = (
                float(room_config["hvac"]["cooling_capacity_kw"]) * delivered_fraction
            )

        hvac_power = (
            float(room_config["hvac"]["rated_power_kw"])
            * 1000.0
            * electrical_fraction
            if hvac_on else 0.0
        )

        if not hvac_on:
            delivered_fraction = 0.0
            delivered_cooling_kw = 0.0
            hvac_power = 0.0

        light_power = (
            float(room_config["lighting"]["rated_power_kw"]) * 1000.0
            if light_feedback else 0.0
        )

        faulty.update_temperature(
            outdoor_temperature=outdoor,
            occupancy=occupancy,
            hvac_on=hvac_on,
            dt_seconds=DT_SECONDS,
            cooling_fraction=delivered_fraction,
            cooling_capacity_factor=1.0,
            light_on=light_feedback,
        )

        delta = float(faulty.temperature - baseline.temperature)
        temperature_delta.append(delta)

        hvac_commands.append("ON" if hvac_on else "OFF")
        hvac_feedbacks.append("ON" if hvac_on else "OFF")
        hvac_command_fractions.append(float(requested_fraction))
        hvac_feedback_fractions.append(float(delivered_fraction))
        hvac_powers.append(float(hvac_power))
        cooling_powers.append(float(delivered_cooling_kw))
        light_powers.append(float(light_power))
        light_commands.append("ON" if light_command else "OFF")
        light_feedbacks.append("ON" if light_feedback else "OFF")

        energy_light += light_power * DT_HOURS / 1000.0
        energy_hvac += hvac_power * DT_HOURS / 1000.0
        energy_total += (light_power + hvac_power) * DT_HOURS / 1000.0

        light_energies.append(energy_light)
        hvac_energies.append(energy_hvac)
        total_energies.append(energy_total)

    records["temperature"] = (
        records["temperature"].astype(float) + np.asarray(temperature_delta)
    ).round(3)

    records["hvac_command"] = hvac_commands
    records["hvac_feedback"] = hvac_feedbacks
    records["hvac_command_fraction"] = np.asarray(hvac_command_fractions).round(5)
    records["hvac_feedback_fraction"] = np.asarray(hvac_feedback_fractions).round(5)
    records["hvac_power_w"] = np.asarray(hvac_powers).round(2)
    records["hvac_cooling_power_kw"] = np.asarray(cooling_powers).round(3)

    records["light_command"] = light_commands
    records["light_feedback"] = light_feedbacks
    records["light_power_w"] = np.asarray(light_powers).round(2)

    records["light_energy_kwh"] = np.asarray(light_energies).round(5)
    records["hvac_energy_kwh"] = np.asarray(hvac_energies).round(5)
    records["total_energy_kwh"] = np.asarray(total_energies).round(5)
    records["energy_kwh"] = records["total_energy_kwh"]
    records["total_power_w"] = (
        records["light_power_w"] + records["hvac_power_w"]
    ).round(2)

    return records, np.asarray(temperature_delta)


def apply_z2_faults(source_zone, events):
    """Apply F1 and F6 to Z2 without changing its physical thermal state."""

    records = source_zone.copy().reset_index(drop=True)
    times = pd.to_datetime(records["timestamp"], utc=True)

    f1 = next(e for e in events if e["fault_type"] == "F1")
    f6 = next(e for e in events if e["fault_type"] == "F6")

    f1_mask = event_mask(times, f1)
    f6_mask = event_mask(times, f6)

    rated_light = float(records.loc[~f1_mask, "light_power_w"].max())
    if not np.isfinite(rated_light) or rated_light <= 0:
        raise ValueError("Could not determine Z2 rated lighting power")

    records.loc[f1_mask, "light_command"] = "ON"
    records.loc[f1_mask, "light_feedback"] = "ON"
    records.loc[f1_mask, "light_power_w"] = rated_light

    # F1 extra lighting energy is added to the untouched source counters.
    extra_energy = np.zeros(len(records), dtype=float)
    extra_energy[f1_mask.to_numpy()] = rated_light * DT_HOURS / 1000.0
    cumulative_extra = np.cumsum(extra_energy)

    records["light_energy_kwh"] = (
        records["light_energy_kwh"].astype(float) + cumulative_extra
    ).round(5)
    records["total_energy_kwh"] = (
        records["total_energy_kwh"].astype(float) + cumulative_extra
    ).round(5)
    records["energy_kwh"] = records["total_energy_kwh"]

    records.loc[f1_mask, "total_power_w"] = (
        records.loc[f1_mask, "light_power_w"]
        + records.loc[f1_mask, "hvac_power_w"]
    ).round(2)

    # F6 freezes only the reported sensor value; physical state is untouched.
    if not f6_mask.any():
        raise ValueError("F6 event window has no samples")

    frozen_value = float(records.loc[f6_mask, "temperature"].iloc[0])
    records.loc[f6_mask, "temperature"] = frozen_value

    return records, frozen_value, rated_light


def build_ground_truth(events, output, deltas):
    rows = []

    for event in events:
        start = utc(event["start"])
        end = utc(event["end"])
        duration = (end - start).total_seconds() / 3600.0
        count = int(round(duration * 3600 / DT_SECONDS))

        row = {
            "event_id": event["event_id"],
            "fault_type": event["fault_type"],
            "room_id": event["room_id"],
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "duration_hours": duration,
            "affected_records": count,
            "random_seed": SEED,
            "event_schedule_mode": SCHEDULE_MODE,
            "description": event["description"],
        }

        if event["fault_type"] == "F3":
            row.update({
                "hvac_fraction": 0.21,
                "occupancy_during_fault": 0,
            })

        elif event["fault_type"] == "F4":
            row.update({
                "cop_factor": 0.60,
                "nominal_cop": 3.0,
                "fault_cop": 1.8,
            })

        elif event["fault_type"] == "F5":
            row.update({
                "cooling_capacity_factor": 0.50,
                "nominal_cop": 3.0,
                "fault_cop": 3.0,
            })

        elif event["fault_type"] == "F6":
            row["sensor_behavior"] = "temperature_reading_frozen"

        rows.append(row)

    return pd.DataFrame(rows)


def main():
    if OUTPUT_DATA.exists() or OUTPUT_GT.exists():
        raise FileExistsError(
            "V2 output already exists. Refusing to overwrite either output."
        )

    if not INPUT.exists():
        raise FileNotFoundError(INPUT)

    if not CONFIG.exists():
        raise FileNotFoundError(CONFIG)

    print("Reading natural source and building configuration...")
    source_hash_before = sha256(INPUT)

    df = pd.read_csv(INPUT)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    with CONFIG.open("r", encoding="utf-8") as stream:
        config = yaml.safe_load(stream)

    validate_inputs(df, config)

    zones_config = {room["id"]: room for room in config["rooms"]}
    if set(zones_config) != {"Z1", "Z2", "Z3"}:
        raise ValueError("Unexpected zone configuration keys")

    event_lookup = make_event_lookup()

    # Validate event durations, locations, and same-zone overlap.
    for event in EVENTS:
        start = utc(event["start"])
        end = utc(event["end"])
        if end <= start:
            raise ValueError(f"Invalid event interval: {event['event_id']}")

        if event["room_id"] == V1_FAULT_ZONES[event["fault_type"]]:
            raise ValueError(
                f"{event['fault_type']} V2 location repeats its V1 location"
            )

    for room_id in ("Z1", "Z2", "Z3"):
        room_events = [e for e in EVENTS if e["room_id"] == room_id]
        ordered = sorted(room_events, key=lambda x: utc(x["start"]))
        for previous, current in zip(ordered, ordered[1:]):
            if utc(current["start"]) < utc(previous["end"]):
                raise ValueError(
                    f"Overlapping events in {room_id}: "
                    f"{previous['event_id']} and {current['event_id']}"
                )

    generated_zones = []
    replay_deltas = {}

    for room_id in ("Z1", "Z3"):
        print(f"Replaying complete 42-day thermal history for {room_id}...")

        source_zone = (
            df[df["room_id"] == room_id]
            .sort_values("timestamp")
            .reset_index(drop=True)
        )

        room_events = [
            e for e in event_lookup.values()
            if e["room_id"] == room_id
        ]

        if not room_events:
            print(
                f"No V2 faults in {room_id}; "
                "preserving its natural source records unchanged."
            )
            generated_zones.append(source_zone.copy())
            continue

        replayed, delta = replay_thermal_zone(
            source_zone,
            zones_config[room_id],
            room_events,
        )

        replay_deltas[room_id] = delta
        generated_zones.append(replayed)

    print("Applying sensor and lighting faults to Z2...")
    source_z2 = (
        df[df["room_id"] == "Z2"]
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    z2_events = [
        e for e in event_lookup.values()
        if e["room_id"] == "Z2"
    ]

    z2, frozen_value, z2_rated_light = apply_z2_faults(
        source_z2,
        z2_events,
    )
    generated_zones.append(z2)

    combined = pd.concat(generated_zones, ignore_index=True)
    combined = combined[
        (combined["timestamp"] >= V2_START)
        & (combined["timestamp"] < V2_END)
    ].copy()

    combined = combined.sort_values(
        ["timestamp", "room_id"]
    ).reset_index(drop=True)

    # Expected V2 window: 7 days, 5-minute samples, 3 zones.
    if len(combined) != 6048:
        raise ValueError(f"Expected 6048 V2 rows, found {len(combined)}")

    zone_counts = combined.groupby("room_id").size().to_dict()
    if zone_counts != {"Z1": 2016, "Z2": 2016, "Z3": 2016}:
        raise ValueError(f"Unexpected V2 zone counts: {zone_counts}")

    if combined.duplicated(["room_id", "timestamp"]).any():
        raise ValueError("Duplicate records detected in V2")

    # Verify event sample counts and essential physical conditions.
    for event in EVENTS:
        start = utc(event["start"])
        end = utc(event["end"])
        subset = combined[
            (combined["room_id"] == event["room_id"])
            & (combined["timestamp"] >= start)
            & (combined["timestamp"] < end)
        ]

        expected = int((end - start).total_seconds() / DT_SECONDS)
        if len(subset) != expected:
            raise ValueError(
                f"{event['event_id']}: expected {expected} records, "
                f"found {len(subset)}"
            )

        fault = event["fault_type"]

        if fault == "F1":
            if not (subset["light_command"] == "ON").all():
                raise ValueError("F1 lighting command is not ON throughout")
            if not (subset["light_feedback"] == "ON").all():
                raise ValueError("F1 lighting feedback is not ON throughout")
            if not (subset["person_count"] == 0).all():
                raise ValueError("F1 event contains occupied samples")

        elif fault == "F4":
            active = subset[subset["hvac_feedback"] == "ON"]
            if active.empty:
                raise ValueError("F4 has no active HVAC samples")

            cop_estimate = (
                active["hvac_cooling_power_kw"].astype(float) * 1000.0
                / active["hvac_power_w"].astype(float)
            )
            cop_estimate = cop_estimate.replace([np.inf, -np.inf], np.nan).dropna()

            if cop_estimate.empty or not np.isclose(
                cop_estimate.median(), 1.8, atol=0.03
            ):
                raise ValueError(
                    f"F4 effective COP check failed: "
                    f"{cop_estimate.median() if not cop_estimate.empty else 'N/A'}"
                )

        elif fault == "F6":
            if subset["temperature"].nunique() != 1:
                raise ValueError("F6 temperature reading is not frozen")

    # Power balance and energy monotonicity checks.
    balance = (
        combined["total_power_w"].astype(float)
        - combined["light_power_w"].astype(float)
        - combined["hvac_power_w"].astype(float)
    )
    if balance.abs().max() > 0.011:
        raise ValueError("Total power balance check failed")

    for room_id, group in combined.groupby("room_id"):
        group = group.sort_values("timestamp")
        for column in (
            "light_energy_kwh",
            "hvac_energy_kwh",
            "total_energy_kwh",
        ):
            differences = group[column].astype(float).diff().dropna()
            if (differences < -0.000011).any():
                raise ValueError(
                    f"Energy counter decreases in {room_id}: {column}"
                )

    # Build ground truth for the three approved V2 events.
    ground_truth = build_ground_truth(EVENTS, combined, replay_deltas)

    ground_truth.loc[
        ground_truth["fault_type"] == "F6",
        "frozen_temperature_value",
    ] = frozen_value

    ground_truth.loc[
        ground_truth["fault_type"] == "F1",
        "rated_light_power_w",
    ] = z2_rated_light

    # Final source integrity check before writing.
    if sha256(INPUT) != source_hash_before:
        raise RuntimeError("Natural source file changed during generation")

    # Stage both outputs before publishing either final file.
    OUTPUT_DATA.parent.mkdir(parents=True, exist_ok=True)

    temp_data = OUTPUT_DATA.with_name(OUTPUT_DATA.name + ".tmp")
    temp_gt = OUTPUT_GT.with_name(OUTPUT_GT.name + ".tmp")

    if temp_data.exists() or temp_gt.exists():
        raise FileExistsError(
            "A temporary V2 output already exists. "
            "Inspect it before retrying; refusing to overwrite."
        )

    data_published = False
    gt_published = False

    try:
        combined.to_csv(temp_data, index=False)
        ground_truth.to_csv(temp_gt, index=False)

        temp_data.replace(OUTPUT_DATA)
        data_published = True

        temp_gt.replace(OUTPUT_GT)
        gt_published = True

    except Exception:
        # Remove only files created during this publishing attempt.
        if data_published and OUTPUT_DATA.exists():
            OUTPUT_DATA.unlink()
        if gt_published and OUTPUT_GT.exists():
            OUTPUT_GT.unlink()

        if temp_data.exists():
            temp_data.unlink()
        if temp_gt.exists():
            temp_gt.unlink()

        raise

    print("\n========== V2 GENERATION COMPLETED ==========")
    print(f"Data file: {OUTPUT_DATA}")
    print(f"Ground truth: {OUTPUT_GT}")
    print(f"Rows: {len(combined)}")
    print(f"Rows per zone: {zone_counts}")
    print(f"Events: {len(ground_truth)}")
    print(f"F6 frozen temperature: {frozen_value:.3f} C")
    print(f"Seed metadata: {SEED}")
    print(f"Schedule mode: {SCHEDULE_MODE}")
    print(f"Source SHA-256 unchanged: {source_hash_before}")
    print("Detection thresholds were not used or modified.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"\nV2 GENERATION FAILED: {exc}", file=sys.stderr)
        raise
