import json
import time
import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

client = mqtt.Client()
client.connect(BROKER, PORT, 60)

# Sequential test scenarios matching the project contract
SCENARIOS = [
    ("Normal Operation (Working Hours)", "Z1", 1, 15),
    ("Fault F1: After-Hours Lighting with No Occupancy", "Z1", 1, 0),
    ("Disguised Event D2: Evening Cleaning Crew (3 persons)", "Z1", 1, 3),
    ("Fault F2: Stuck Lighting in Hall", "Z2", 1, 0),
    ("Disguised Event D3: Weekend Meeting in Hall", "Z2", 1, 10),
    ("Normal Corridor Shutdown", "Z3", 0, 0),
]

sim_time = 1700000000  # Default timestamp (Unix UTC)

print("Starting mock publisher to Mosquitto...")

for title, zone, light_state, occ in SCENARIOS:
    print(f"\n--- Publishing: {title} ({zone}) ---")

    # 1) Publish lighting state
    light_payload = json.dumps({"sim_time": sim_time, "state": light_state})
    client.publish(f"bms/{zone}/light_state", light_payload, qos=1, retain=False)

    # 2) Publish environment and occupancy data
    env_payload = json.dumps({
        "sim_time": sim_time,
        "temp_in": 23.5,
        "temp_out": 30.0,
        "occ": occ,
    })
    client.publish(f"bms/{zone}/env", env_payload, qos=1, retain=False)

    sim_time += 300  # Increment by 5 minutes (Δt = 300s per contract)
    time.sleep(2)    # Wait 2 seconds to observe output clearly

client.disconnect()
print("\nMock publishing finished successfully.")