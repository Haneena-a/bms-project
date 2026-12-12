from pathlib import Path
import pandas as pd


# ============================================================
# F6 - Temperature Sensor Freeze
# Independent V1 fault generator
# ============================================================

INPUT_FILE = Path("output/data_normal_42d_RC_precision.csv")

OUTPUT_FILE = Path("output/data_v1_f6.csv")
GROUND_TRUTH_FILE = Path("output/ground_truth_v1_f6.csv")

ROOM_ID = "Z1"
EVENT_ID = "F6_V1_001"

EVENT_START = pd.Timestamp("2026-01-25 03:25:00", tz="UTC")
EVENT_END = pd.Timestamp("2026-01-25 04:25:00", tz="UTC")

EXPECTED_DURATION_MINUTES = 60
EXPECTED_INTERVAL_MINUTES = 5
EXPECTED_RECORDS = 12

V1_START = pd.Timestamp("2026-01-22 00:00:00", tz="UTC")
V1_END = pd.Timestamp("2026-02-05 00:00:00", tz="UTC")


def main():

    # --------------------------------------------------------
    # 1. Check paths and prevent accidental overwrite
    # --------------------------------------------------------

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Input dataset not found: {INPUT_FILE}"
        )

    if OUTPUT_FILE.exists():
        raise FileExistsError(
            f"Output already exists: {OUTPUT_FILE}"
        )

    if GROUND_TRUTH_FILE.exists():
        raise FileExistsError(
            f"Ground truth already exists: {GROUND_TRUTH_FILE}"
        )

    # --------------------------------------------------------
    # 2. Load original dataset
    # --------------------------------------------------------

    original = pd.read_csv(INPUT_FILE)

    required_columns = {
        "timestamp",
        "room_id",
        "temperature",
        "outdoor_temperature",
        "hvac_command",
        "hvac_feedback",
        "hvac_feedback_fraction"
    }

    missing = required_columns - set(original.columns)

    if missing:
        raise ValueError(
            f"Missing required columns: {sorted(missing)}"
        )

    original["timestamp"] = pd.to_datetime(
        original["timestamp"],
        utc=True
    )

    # --------------------------------------------------------
    # 3. Extract the official V1 period
    # --------------------------------------------------------

    v1 = original[
        (original["timestamp"] >= V1_START) &
        (original["timestamp"] < V1_END)
    ].copy()

    v1 = v1.sort_values(
        ["timestamp", "room_id"]
    ).reset_index(drop=True)

    if len(v1) != 12096:
        raise ValueError(
            f"Unexpected V1 record count: {len(v1)}"
        )

    zone_counts = v1["room_id"].value_counts().to_dict()

    expected_zones = {
        "Z1": 4032,
        "Z2": 4032,
        "Z3": 4032
    }

    if zone_counts != expected_zones:
        raise ValueError(
            f"Unexpected zone distribution: {zone_counts}"
        )

    # --------------------------------------------------------
    # 4. Select the F6 event window
    # --------------------------------------------------------

    mask = (
        (v1["room_id"] == ROOM_ID) &
        (v1["timestamp"] >= EVENT_START) &
        (v1["timestamp"] < EVENT_END)
    )

    event = v1.loc[mask].copy()

    if len(event) != EXPECTED_RECORDS:
        raise ValueError(
            f"Expected {EXPECTED_RECORDS} F6 samples, "
            f"found {len(event)}"
        )

    gaps = event["timestamp"].diff().dropna()

    expected_gap = pd.Timedelta(
        minutes=EXPECTED_INTERVAL_MINUTES
    )

    if not (gaps == expected_gap).all():
        raise ValueError(
            "F6 samples are not continuous 5-minute records"
        )

    actual_duration = (
        EVENT_END - EVENT_START
    ).total_seconds() / 60

    if actual_duration != EXPECTED_DURATION_MINUTES:
        raise ValueError(
            f"Unexpected event duration: {actual_duration}"
        )

    # --------------------------------------------------------
    # 5. Capture the original sensor reading
    # --------------------------------------------------------

    frozen_value = float(
        event["temperature"].iloc[0]
    )

    natural_range = float(
        event["temperature"].max() -
        event["temperature"].min()
    )

    if abs(frozen_value - 28.744) > 0.001:
        raise ValueError(
            f"Unexpected frozen value: {frozen_value}"
        )

    if natural_range < 1.0:
        raise ValueError(
            "Insufficient natural temperature variation "
            "for a meaningful freeze event"
        )

    # --------------------------------------------------------
    # 6. Inject sensor freeze
    # --------------------------------------------------------

    # Only the reported temperature reading is modified.
    # All other columns and records remain unchanged.

    v1.loc[mask, "temperature"] = frozen_value

    # --------------------------------------------------------
    # 7. Build Ground Truth
    # --------------------------------------------------------

    ground_truth = pd.DataFrame([{
        "event_id": EVENT_ID,
        "fault_type": "F6",
        "room_id": ROOM_ID,
        "start_time": EVENT_START.isoformat(),
        "end_time": EVENT_END.isoformat(),
        "duration_hours": actual_duration / 60,
        "affected_records": len(event),
        "sensor_name": "temperature",
        "frozen_value_celsius": frozen_value,
        "natural_temperature_range_celsius": natural_range,
        "description": (
            "Temperature sensor reading frozen at its first "
            "event value for 60 minutes. Only the reported "
            "temperature column is modified; other telemetry "
            "fields and zones are preserved."
        )
    }])

    # --------------------------------------------------------
    # 8. Save separate V1 and Ground Truth files
    # --------------------------------------------------------

    v1.to_csv(OUTPUT_FILE, index=False)

    ground_truth.to_csv(
        GROUND_TRUTH_FILE,
        index=False
    )

    # --------------------------------------------------------
    # 9. Report
    # --------------------------------------------------------

    print("=" * 60)
    print("F6 GENERATION COMPLETED")
    print("=" * 60)

    print(f"Input: {INPUT_FILE}")
    print(f"Output: {OUTPUT_FILE}")
    print(f"Ground Truth: {GROUND_TRUTH_FILE}")

    print(f"V1 records: {len(v1)}")
    print(f"Event ID: {EVENT_ID}")
    print(f"Room: {ROOM_ID}")
    print(f"Start: {EVENT_START}")
    print(f"End (exclusive): {EVENT_END}")
    print(f"Duration: {actual_duration} minutes")
    print(f"Affected records: {len(event)}")
    print(f"Frozen value: {frozen_value} °C")
    print(f"Natural temperature range: {natural_range} °C")


if __name__ == "__main__":
    main()
