import argparse
import json
import time
from pathlib import Path

import yaml
import pandas as pd
import paho.mqtt.client as mqtt


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Publish BMS CSV telemetry records through MQTT."
    )

    parser.add_argument(
        "--input",
        type=Path,
        default=Path("output/data_v0.csv"),
        help="Input CSV dataset (default: output/data_v0.csv)"
    )

    return parser.parse_args()


def convert_value(value):
    """Convert pandas/NumPy values into JSON-compatible Python values."""

    if pd.isna(value):
        return None

    if hasattr(value, "item"):
        value = value.item()

    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()

    return value


def main():
    args = parse_arguments()
    input_file = args.input

    if not input_file.exists():
        raise FileNotFoundError(
            f"Input dataset not found: {input_file}"
        )

    # --------------------------------------------------------
    # 1. Load MQTT configuration
    # --------------------------------------------------------

    with open("config/mqtt_config.yaml", "r") as f:
        config = yaml.safe_load(f)

    mqtt_config = config["mqtt"]
    publishing_config = config["publishing"]

    # --------------------------------------------------------
    # 2. Load selected dataset
    # --------------------------------------------------------

    data = pd.read_csv(input_file)

    required_columns = {
        "timestamp",
        "room_id",
        "temperature"
    }

    missing = required_columns - set(data.columns)

    if missing:
        raise ValueError(
            f"Dataset is missing required columns: {sorted(missing)}"
        )

    max_records = publishing_config.get("max_records")

    if max_records is not None:
        data = data.head(int(max_records))

    if data.empty:
        raise ValueError(
            f"No records found in dataset: {input_file}"
        )

    print("=" * 60)
    print("BMS MQTT PUBLISHER")
    print("=" * 60)
    print(f"Input dataset: {input_file}")
    print(f"Total columns: {len(data.columns)}")
    print(f"Records to publish: {len(data)}")
    print(f"Broker: {mqtt_config['broker']}:{mqtt_config['port']}")
    print(f"Topic: {mqtt_config['topic']}")
    print("=" * 60)

    # --------------------------------------------------------
    # 3. Create MQTT client
    # --------------------------------------------------------

    client = mqtt.Client(
        client_id=mqtt_config["client_id"]
    )

    connected = False

    try:
        print(
            f"Connecting to {mqtt_config['broker']}:"
            f"{mqtt_config['port']} ..."
        )

        client.connect(
            mqtt_config["broker"],
            int(mqtt_config["port"]),
            int(mqtt_config["keepalive"])
        )

        connected = True
        client.loop_start()

        sent = 0

        # ----------------------------------------------------
        # 4. Publish records
        # ----------------------------------------------------

        for record in data.to_dict(orient="records"):

            payload_record = {
                key: convert_value(value)
                for key, value in record.items()
            }

            payload = json.dumps(
                payload_record,
                ensure_ascii=False,
                allow_nan=False
            )

            result = client.publish(
                mqtt_config["topic"],
                payload=payload,
                qos=int(mqtt_config["qos"])
            )

            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError(
                    f"Publish failed with code: {result.rc}"
                )

            result.wait_for_publish(timeout=10)

            if not result.is_published():
                raise TimeoutError(
                    "MQTT message was not confirmed"
                )

            sent += 1

            print(
                f"Published record {sent}/{len(data)}: "
                f"{payload_record['room_id']}"
            )

            time.sleep(
                float(publishing_config["interval_seconds"])
            )

        print("\nMQTT PUBLISHING COMPLETED")
        print(f"Messages sent: {sent}")
        print(f"Dataset: {input_file}")
        print(f"Topic: {mqtt_config['topic']}")

    finally:
        if connected:
            client.disconnect()
            client.loop_stop()


if __name__ == "__main__":
    main()
