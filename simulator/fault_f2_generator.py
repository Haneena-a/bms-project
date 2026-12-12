import os
import pandas as pd

INPUT_FILE = "output/data_normal_42d_RC_precision.csv"
OUTPUT_FILE = "output/data_v1_f2.csv"
GROUND_TRUTH_FILE = "output/ground_truth_v1_f2.csv"

STEP_SECONDS = 300

V1_START = pd.Timestamp("2026-01-22T00:00:00Z")
V1_END = pd.Timestamp("2026-02-05T00:00:00Z")

FAULT_START = pd.Timestamp("2026-01-22T16:30:00Z")
FAULT_END = pd.Timestamp("2026-01-22T19:30:00Z")

FAULT_ZONE = "Z1"
LIGHT_RATED_POWER_W = 4000.0


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():

    print("=" * 60)
    print("F2 STUCK-ON LIGHTING FAULT GENERATOR")
    print("=" * 60)

    for path in (OUTPUT_FILE, GROUND_TRUTH_FILE):
        if os.path.exists(path):
            raise FileExistsError(
                f"{path} already exists. Nothing was overwritten."
            )

    df = pd.read_csv(INPUT_FILE)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    require(len(df) == 36288, "Unexpected input row count.")

    required = {
        "timestamp", "sim_time", "room_id",
        "person_count", "light_command", "light_feedback",
        "light_power_w", "light_energy_kwh",
        "hvac_power_w", "hvac_energy_kwh",
        "total_power_w", "total_energy_kwh", "energy_kwh"
    }

    require(
        required.issubset(df.columns),
        f"Missing columns: {sorted(required - set(df.columns))}"
    )

    df = df.sort_values(
        ["room_id", "sim_time"]
    ).reset_index(drop=True)

    mask = (
        (df["room_id"] == FAULT_ZONE) &
        (df["timestamp"] >= FAULT_START) &
        (df["timestamp"] < FAULT_END)
    )

    event = df.loc[mask]

    require(len(event) == 36, "Expected 36 fault samples.")
    require(
        (event["person_count"] == 0).all(),
        "Occupancy is not zero."
    )
    require(
        (event["light_command"] == "OFF").all(),
        "Natural light command must be OFF."
    )
    require(
        (event["light_feedback"] == "OFF").all(),
        "Natural light feedback must be OFF before fault injection."
    )
    require(
        (event["light_power_w"] == 0).all(),
        "Natural lighting power must be zero before fault injection."
    )

    # F2: actuator is stuck ON despite an OFF command.
    df.loc[mask, "light_command"] = "OFF"
    df.loc[mask, "light_feedback"] = "ON"
    df.loc[mask, "light_power_w"] = LIGHT_RATED_POWER_W

    # Add the extra lighting energy to Z1's cumulative energy counters.
    z1_mask = df["room_id"] == FAULT_ZONE
    z1 = df.loc[z1_mask].copy()

    fault_power = (
        (z1["timestamp"] >= FAULT_START) &
        (z1["timestamp"] < FAULT_END)
    ).astype(float) * LIGHT_RATED_POWER_W

    extra_energy_increment = (
        fault_power * STEP_SECONDS / 3600000
    )

    extra_energy_cumulative = extra_energy_increment.cumsum()

    df.loc[z1_mask, "light_energy_kwh"] = (
        z1["light_energy_kwh"].to_numpy()
        + extra_energy_cumulative.to_numpy()
    )

    df.loc[z1_mask, "total_power_w"] = (
        z1["hvac_power_w"].to_numpy()
        + df.loc[z1_mask, "light_power_w"].to_numpy()
    )

    df.loc[z1_mask, "total_energy_kwh"] = (
        z1["total_energy_kwh"].to_numpy()
        + extra_energy_cumulative.to_numpy()
    )

    df.loc[z1_mask, "energy_kwh"] = (
        df.loc[z1_mask, "total_energy_kwh"].to_numpy()
    )

    # Extract V1.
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

    require(len(affected) == 36, "Incorrect affected sample count.")
    require(
        (affected["light_command"] == "OFF").all(),
        "F2 command must remain OFF."
    )
    require(
        (affected["light_feedback"] == "ON").all(),
        "F2 feedback must be ON."
    )
    require(
        (affected["light_power_w"] == LIGHT_RATED_POWER_W).all(),
        "Incorrect lighting power."
    )
    require(
        (affected["person_count"] == 0).all(),
        "Occupancy changed unexpectedly."
    )

    # Verify that Z2 and Z3 remain identical to the normal dataset.
    original_unaffected = df[
        (df["room_id"] != FAULT_ZONE) &
        (df["timestamp"] >= V1_START) &
        (df["timestamp"] < V1_END)
    ].sort_values(
        ["room_id", "sim_time"]
    ).reset_index(drop=True)

    generated_unaffected = v1[
        v1["room_id"] != FAULT_ZONE
    ].sort_values(
        ["room_id", "sim_time"]
    ).reset_index(drop=True)

    pd.testing.assert_frame_equal(
        original_unaffected,
        generated_unaffected,
        check_dtype=False
    )

    ground_truth = pd.DataFrame([{
        "event_id": "F2_V1_001",
        "fault_type": "F2",
        "room_id": FAULT_ZONE,
        "start_time": FAULT_START.isoformat(),
        "end_time": FAULT_END.isoformat(),
        "duration_hours": 3.0,
        "affected_records": len(affected),
        "occupancy": 0,
        "light_command": "OFF",
        "light_feedback": "ON",
        "light_power_w": LIGHT_RATED_POWER_W,
        "description": (
            "Lighting actuator remains ON despite an OFF command "
            "while the zone is unoccupied."
        )
    }])

    v1.to_csv(OUTPUT_FILE, index=False)
    ground_truth.to_csv(GROUND_TRUTH_FILE, index=False)

    print("\nF2 GENERATION COMPLETED")
    print("=" * 60)
    print("Output:", OUTPUT_FILE)
    print("Ground truth:", GROUND_TRUTH_FILE)
    print("V1 records:", len(v1))
    print("Affected records:", len(affected))
    print("Fault duration: 3 hours")
    print("Command: OFF")
    print("Feedback: ON")
    print("Lighting power:", LIGHT_RATED_POWER_W, "W")
    print("Unaffected zones unchanged: PASS")
    print("F2 validation: PASS")


if __name__ == "__main__":
    main()
